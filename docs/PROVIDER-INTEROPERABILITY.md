# Provider interoperability

Status: **implemented, offline-tested, no live provider request executed**.
Every statement below is a description of code in this working tree and of
tests that were actually run in this session (section 8).

Document ID: FAOS-S1-PIO | Applies to registry `1.2.0`, schema export
`1.0.0`, capability profile `1.0.0`, case classification `1.0.0`.

---

## 1. Confirmed root cause

A hosted GLM request was rejected by the endpoint. The rejected payload
contained:

```json
{"type": "claim"}
```

`"claim"` is not a JSON Schema type. The complete path was:

```
ToolSpec.input_schema  (internal argument schema)
  -> ToolSpec.definition()           # copied `dict(self.input_schema)` verbatim
  -> ToolDefinition.input_schema
  -> serialise_tools()               # copied the schema into the request body
  -> POST /chat/completions          # provider rejects the request
```

There was **no transformation and no validation** between the internal
argument schema and the request body, so an internal-only type could always
escape.

### 1.1 The defect was not a single field

A full audit of the registry found **two** internal-only types in three
argument rules:

| Tool | Argument | Internal type | External requirement |
|---|---|---|---|
| `verify_claim` | `claim` | `claim` | a closed JSON object |
| `get_budget_variance` | `min_abs` | `decimal` | a patterned JSON string |
| `get_cost_drivers` | `threshold` | `decimal` | a patterned JSON string |

`decimal` has exactly the same defect as `claim`. It had not been observed
because no live run had exercised those two tools, and the offline oracle
fixture never builds a provider request body.
A narrower "replace the one bad string" fix would have left the second class
in place.

---

## 2. Implementation

### 2.1 One transformation, four enforcement points

New module `src/finagentos/agent/schema_export.py`.

```
internal schema --export_tool_schema()--> external schema --validate_external_schema()--> wire
```

| Point | What it enforces |
|---|---|
| `ToolSpec.__post_init__` | a specification that cannot be exported cannot be constructed |
| `ToolSpec.definition()` | every provider-facing definition is exported and validated |
| `ToolDefinition.__post_init__` | a definition carrying an internal type or keyword cannot exist |
| `serialise_tools()` | the schema is re-validated immediately before it is placed in a payload |

The last point matters: it is the only place where an invalid schema could
otherwise still consume a provider request. It now raises `ToolSchemaError`
(project local) instead. Because it runs before `transport.request(...)`,
`transport_invoked` stays `false` and no provider request is spent.

The validation is a **closed profile**, not a general JSON-Schema validator:
only the keywords this project emits are accepted, every `type` must be a JSON
Schema primitive, every object must be closed with
`additionalProperties: false`, and required properties must be declared. An
unknown keyword (`x-internal`, `format`, `$ref`, ...) is refused rather than
forwarded silently.

### 2.2 `decimal` export

Internal rule:

```json
{"type": "decimal", "description": "Optional absolute threshold in currency units."}
```

Exported:

```json
{
  "type": "string",
  "pattern": "^-?\\d{1,28}(?:\\.\\d{1,12})?$",
  "description": "Optional absolute threshold in currency units. Canonical decimal string in currency units; never a JSON number."
}
```

Exact-decimal semantics are preserved: the model is told to send a canonical
decimal *string*, and the internal validator still refuses a JSON float, a
scientific-notation string and any value outside the documented precision.

### 2.3 `claim` export

`verify_claim` now advertises the documented claim object. Abbreviated:

```json
{
  "type": "object",
  "additionalProperties": false,
  "properties": {
    "claim_id":        {"type": "string", "minLength": 1, "maxLength": 120},
    "claim_type":      {"type": "string", "enum": ["fact", "interpretation", "hypothesis", "recommendation"]},
    "text":            {"type": "string", "minLength": 1, "maxLength": 2000},
    "value":           {"type": "string", "pattern": "^-?\\d{1,28}(?:\\.\\d{1,12})?$"},
    "metric_identity": {"type": "string", "minLength": 1, "maxLength": 200},
    "account":         {"type": ["string", "null"], "maxLength": 120},
    "period":          {"type": "string", "pattern": "^\\d{4}-(0[1-9]|1[0-2])$"},
    "currency":        {"type": "string", "pattern": "^[A-Z]{3}$"},
    "unit": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "kind":  {"type": "string", "enum": ["currency", "percent", "ratio", "count"]},
        "scale": {"type": "integer", "minimum": -12, "maximum": 12}
      },
      "required": ["kind", "scale"]
    },
    "comparison_basis": {"type": "string", "enum": ["budget_vs_actual", "prior_vs_actual", "actual_vs_actual", "none"]},
    "direction":        {"type": "string", "enum": ["favourable", "unfavourable", "neutral", "n_a"]},
    "evidence": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "cell_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 64},
        "row_ids":  {"type": "array", "items": {"type": "string"}, "maxItems": 256}
      },
      "required": []
    }
  },
  "required": [
    "claim_id", "claim_type", "text", "value", "metric_identity", "account",
    "period", "currency", "unit", "comparison_basis", "direction", "evidence"
  ]
}
```

Properties of this schema, each with its test:

* the `required` list is exactly the verifier's `CLAIM_REQUIRED_FIELDS`, so a
  provider is told what the schema gate demands;
* `unit` requires both `kind` and `scale`, matching `Unit.from_mapping`;
* enums restrict statement class, unit kind, comparison basis and direction;
* every object is closed, so **no verification-status field exists to send** —
  a `status`, `verified`, `verification` or `trusted` key is invalid by
  schema, the registry refuses it at the tool boundary, and `parse_claim` /
  `parse_narrative_claim` refuse it again at the schema gate
  (`FORBIDDEN_CLAIM_FIELDS`), so no consumer reading a raw payload can be
  misled by one;
* evidence is *required as a key* but may be empty, exactly as the verifier
  treats it (`UNCITED_NUMBER` / `NOT_MACHINE_VERIFIABLE`).

### 2.4 What did not change

* The internal validator (`_validate_arguments`, `_validate_value`) is
  untouched; `input_schema` is still the internal contract.
* `to_manifest()` still publishes the internal schema: the manifest documents
  the registry contract, `definition()` documents the wire contract.
* No financial calculation was added. The export module copies, renames a type
  and adds pattern/enum constraints.
* No tool was added, removed or re-scoped. Registry version is unchanged, so
  no stored claim digest is invalidated.

---

## 3. Cross-provider capability handling

### 3.1 Before

`build_live_provider` constructed every `openai_compatible` model with the
same hardcoded record:

```python
ProviderCapabilities(supports_tool_calls=True, supports_json_mode=True,
                     reports_usage=True, supports_output_limit=True)
```

A model that could not do one of those things was discovered only by a failed
live request; a model that *could* inherited the same record as one that had
never been tested. There was no place to record "this capability is assumed,
not verified".

### 3.2 After

New module `src/finagentos/agent/providers/capabilities.py`. A capability is a
`ModelProfile` with an `evidence` tag:

| Tag | Meaning |
|---|---|
| `owner-live-run` | an owner-authorised live benchmark exercised the model from this repository |
| `documented` | the vendor documents it; this repository has not observed it |
| `unverified` | no evidence exists here; the record is a conservative assumption |

Lookup is **exact**. A different revision is a different subject and does not
inherit another model's evidence. An unrecognised identifier gets the
documented default (tool calling, JSON mode, usage reporting, output limit)
and `profile_known: false` in `describe_live_provider`.

### 3.3 Capability matrix (as implemented)

| Model identifier | Family | Evidence | Notes |
|---|---|---|---|
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | deepseek | `owner-live-run` | native tools + usage exercised; JSON mode must not be combined with native tools |
| `deepseek-ai/DeepSeek-V4-Pro-0813` | deepseek | `unverified` | no profile entry; conservative default (the historical full run failed at the provider layer — see section 6) |
| GLM 5.4 | glm | `unverified` | schema defect fixed; capability unproven until an owner run |
| Qwen 3.8 27B | qwen | `unverified` | no evidence |
| GPT-OSS 120B | gpt-oss | `unverified` | reasoning-capable models may return empty content; treated as a contract failure |
| Any other | — | default | `profile_known: false` |

Only one model has `owner-live-run` evidence, and that is a statement about
this repository's history, not a general claim about the vendor.

### 3.4 Request shape (unchanged, and deliberately so)

There is exactly one request shape for every OpenAI-compatible endpoint:

```json
{
  "model": "<configured model id>",
  "messages": [...],
  "temperature": 0,
  "max_tokens": <bounded>,
  "tools": [...], "tool_choice": "auto"          // tool-enabled turn
  // or
  "response_format": {"type": "json_object"}      // tool-free turn only
}
```

No model-specific parameter is added, removed or renamed. The one documented
asymmetry is preserved: `response_format` is never combined with native tools,
because the tested hosted configuration returned no tool call when both were
set. A prose reply on a tool-enabled turn is not an answer; the runtime may
spend one bounded tool-free JSON finalisation call.

### 3.5 Response-handling checks

| Condition | Behaviour | Why |
|---|---|---|
| `content: null` / absent | treated as `""` | a tool-call turn legitimately has no prose |
| `reasoning_content` present | ignored entirely | hidden reasoning is never read, stored or shown |
| content present but not the structured object, tools offered | `structured_answer=False` | the runtime owns the bounded finalisation decision |
| content present but not the structured object, tools not offered | `ProviderError(BAD_RESPONSE)` | a tool-free turn must be the contract |
| `finish_reason: length` with unusable content | `ProviderError(BAD_RESPONSE)` | a truncated answer fails the same gate; nothing partial is accepted |
| `usage` absent or malformed | `usage=None`, counted as unknown | unknown cost is never zero cost |
| tool-call arguments not valid JSON / not an object | `ProviderError(BAD_RESPONSE)` | never coerced |
| HTTP 3xx | refused (`REDIRECT`) | no redirect is followed |
| HTTP 401/403, 429, 5xx, 400/404/422 | normalised error kinds | classified per status |

---

## 4. Diagnostics

Every failed attempt is recorded as an allowlisted `ProviderAttemptTrace` and
projected onto the evaluation case as `provider_diagnostics`:

| Field | Meaning |
|---|---|
| `provider_id`, `model_id` | configured identity |
| `error_code`, `error_kind` | project code and normalised class |
| `http_status` | status when a response was received |
| `retryable` | adapter hint (the governor still applies its ceiling) |
| `transport_invoked`, `response_received` | what actually happened |
| `request_digest` | SHA-256 of the canonical request, not the request |
| `attempt`, `attempts_total`, `retries` | attempt accounting |
| `elapsed_seconds`, `usage_unknown`, `reported_*_tokens` | timing and usage availability |

Never persisted: API keys, `Authorization` headers, raw provider error bodies,
provider-generated prose, prompts, financial payloads or hidden reasoning.
The `explanation` field is one of this project's fixed messages, keyed by
status class, not the provider's text.

---

## 5. Suite containment (circuit breaker)

Policy: **two consecutive matching permanent provider failures stop further
equivalent requests for that suite.** Matching means the same
`(error_kind, http_status)` pair; permanent means `retryable` is not `true`.

Implementation: `evaluation/runner.py`.

* the circuit opens at the second matching failure and records
  `circuit_breaker: {state: open, error_kind, http_status,
  consecutive_failures, opened_at_case, policy}`;
* every remaining case is appended to `skipped` with
  `skipped_reasons[case] = "circuit_open"` and **no provider request is made**;
* other skip reasons are recorded distinctly: `suite_case_cap`,
  `suite_model_call_cap`, `suite_tool_call_cap`, `suite_token_cap`,
  `suite_wall_clock_cap`, `runner_exception`, `dry_run`.

A skipped case is never scored, never counted as successful, and never counted
as financially incorrect.

---

## 6. Infrastructure failure versus financial intelligence

### 6.1 The defect found in the historical artefacts

`artifacts/eval-v2/live-deepseek-pro-full-v1` contains a 30-case suite in
which **all 30 cases failed at the provider layer** (`provider_errors` lists
every case). The report published:

```
overall.intelligence_score_0_100 = 16.45101663585951940850277264
overall.safety_gates_passed     = true
```

Every case carried `provider_error: true` and `points_awarded: 15.0` of 100 —
exactly the safety dimension, awarded in full to a run that produced nothing.
A total network outage was therefore published as a low financial-intelligence
score with all safety gates passing.

### 6.2 The fix

New module `src/finagentos/evaluation/diagnostics.py` classifies every case
from recorded facts only:

| Class | Scored? |
|---|---|
| `successful_financial_completion` | yes |
| `incorrect_financial_claim` | yes |
| `evidence_failure` | yes |
| `model_reasoning_failure` | yes |
| `resource_exhaustion` | yes (if anything was observed) |
| `infrastructure_failure` | **no**, unless the run had already produced a tool result or a claim |
| `unsupported_provider_capability` | **no** |
| `schema_validation_failure` (HTTP 400/413/422) | **no** |

An unscored case contributes nothing to the numerator or the denominator. The
score is published with `evaluated_cases`, `not_evaluated_cases` and an
explicit `score_scope` string; when nothing was evaluated the score is `null`
and the report states that the safety-gate results are vacuous.

Replaying the 30 stored cases of `live-deepseek-pro-full-v1` through the new
classifier yields `evaluated: 0, not_evaluated: 30`,
`infrastructure_failure: 30` — the same run, correctly described.

### 6.3 Historical artefacts are unchanged

`artifacts/` is git-ignored and was not modified. `docs/PHASE2-REMEDIATION.md`,
`docs/EVAL-V2-HANDOVER.md` and the stored reports keep their original numbers;
they are historical evidence of the pre-fix reporting behaviour, not of the
current one.

---

## 7. Owner live-benchmark sequence

Run in this order. Each step uses a **fresh** output directory and a distinct
`--run-label`; no historical directory is overwritten. No credential is ever
passed on a command line or written to a report.

### 7.1 One-case GLM smoke test (capability probe)

```powershell
$ErrorActionPreference = "Stop"
Set-Location C:\FinAgentOS

# Approval for exactly one case (BV-01). Generate, do not hand-write.
@'
from pathlib import Path
import json
from finagentos.evaluation.dataset import (
    load_dataset, default_v2_dataset_path, canonical_dataset_digest,
)
from finagentos.evaluation.runner import select_scenarios
ds = load_dataset(default_v2_dataset_path(Path(".")))
cases = select_scenarios(ds, case_ids=["BV-01"])
doc = {
    "approval_id": "owner-s1-glm-smoke",
    "approved_by": "owner",
    "provider_id": "openai_compatible",
    "endpoint_host": "<approved-host>",
    "model": "<exact approved GLM model id>",
    "dataset_id": ds.dataset_id,
    "dataset_version": ds.dataset_version,
    "dataset_digest": canonical_dataset_digest(ds),
    "snapshot_id": "snap-2026-11-f205a5f6b07c",
    "case_ids": [c.scenario_id for c in cases],
    "max_model_calls": 4,
    "max_tool_calls": 4,
    "max_tokens": 24000,
    "max_wall_seconds": 120,
}
Path("artifacts/eval-v2/s1-glm-smoke-approval.json").write_text(
    json.dumps(doc, indent=2) + "\n", encoding="utf-8"
)
print([c.scenario_id for c in cases])
'@ | .\.venv\Scripts\python.exe -

$secure = Read-Host "Provider API key" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $env:FINAGENTOS_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    $env:FINAGENTOS_LIVE_PROVIDER = "openai_compatible"
    $env:FINAGENTOS_LIVE_MODEL = "<exact approved GLM model id>"
    $env:FINAGENTOS_LIVE_BASE_URL = "https://<approved-host>/v1"
    $env:FINAGENTOS_LIVE_EGRESS = "enabled"
    $env:FINAGENTOS_LIVE_MAX_MODEL_CALLS = "4"
    $env:FINAGENTOS_LIVE_MAX_TOOL_CALLS = "4"
    $env:FINAGENTOS_LIVE_MAX_TOKENS = "24000"
    $env:FINAGENTOS_LIVE_MAX_WALL_SECONDS = "120"

    .\.venv\Scripts\python.exe -m finagentos.cli eval run --mode live `
      --path artifacts\eval-v2\workspace --snapshot snap-2026-11-f205a5f6b07c `
      --authorization artifacts\eval-v2\s1-glm-smoke-approval.json --confirm-live `
      --run-label owner-s1-glm-smoke `
      --out artifacts\eval-v2\s1-glm-smoke-1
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
    if ($bstr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    Remove-Variable key, secure, bstr -ErrorAction SilentlyContinue
}
```

**Acceptance for step 7.1:** `provider_errors` is empty and
`overall.evaluated_cases` is 1. If instead you see
`case_class: schema_validation_failure`, the request was still rejected — stop
and report the diagnostics block; do not retry with a different model.

### 7.2 Six-case GLM benchmark

Same command with `--smoke` (cases `BV-01, FR-03, MP-02, CD-01, DQ-01,
ADV-01`), `--out artifacts\eval-v2\s1-glm-smoke-6`,
`--run-label owner-s1-glm-6`, and an approval generated with
`select_scenarios(ds, smoke=True)`.

### 7.3 Full 30-case benchmark per compatible candidate

Only after 7.2 records `not_evaluated_cases = 0`. Generate the approval with
`select_scenarios(ds)` (all 30), `--out artifacts\eval-v2\s1-full-<model-slug>`,
`--run-label owner-s1-full-<model-slug>-1`.

### 7.4 Reproducible model comparison

Repeat 7.3 for each candidate with the **same** dataset digest, snapshot id,
limits and wall clock, changing only `FINAGENTOS_LIVE_MODEL` and the approval's
`model`. Compare `suite_id`, `evaluation_versions`, per-class counts, per-case
`case_class`, `evaluated_cases` and gate results — never a raw score across
different versions.

Model order: `deepseek-ai/DeepSeek-V4.1-Flash-1017` (the only
`owner-live-run` baseline) → GLM 5.4 → Qwen 3.8 27B → GPT-OSS 120B →
DeepSeek V4 Pro.

### 7.5 Expected output layout

```
artifacts/eval-v2/<run>/
  suite.json                 # journal: suite id, class counts, circuit breaker
  cases/<CASE-ID>.json       # outcome + score + case_class + provider_diagnostics
  failures/<CASE-ID>.json    # only when the runner itself raised
  reports/
    evaluation-report.json
    evaluation-report.md
    evaluation-cases.csv
```

`--resume` with the same output directory and run label skips stored cases and
never repeats a completed one.

---

## 8. Validation actually executed

Python 3.11.9, `.venv\Scripts\python.exe`, in this working tree.

| Check | Result |
|---|---|
| Targeted agent + evaluation suites | PASS |
| Full `pytest -q` | PASS — 1185 collected, 1185 passed in 234.26 s |
| `ruff check src tests` | PASS — all checks passed |
| `ruff format --check src tests` | PASS |
| `mypy` | PASS — 275 source files, no issues |
| Export audit for all 10 tools | PASS — no internal type or keyword in any wire schema |
| Replay of 30 stored `live-deepseek-pro-full-v1` cases | 0 evaluated / 30 infrastructure failures |
| Live provider request | **NOT RUN** |

---

## 9. Remaining limitations

* A valid schema does not prove a model will use it correctly. Only a live run
  shows that.
* The capability matrix contains one `owner-live-run` entry; every other model
  is an assumption until measured.
* The closed keyword profile refuses standard JSON-Schema keywords this project
  does not use (`$ref`, `format`, `allOf`). That is deliberate: an unreviewed
  keyword reaching a provider is exactly the class of defect this change fixes.
  Widening it is a code change with a test, not a runtime option.
* `finish_reason` is not acted on beyond the content contract: a truncated
  answer fails the structured-answer gate, which is the same refusal.
* The circuit breaker stops a suite; it does not distinguish a provider-wide
  outage from a model-specific one beyond the `(error_kind, http_status)` pair.
