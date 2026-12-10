# AI evaluation framework

> The professional 30-case benchmark, its independent golden references, the
> Financial Intelligence Score and the safety gates are specified in
> `docs/AI-EVALUATION-V2.md`. This document describes the original 27-question
> offline suite and remains accurate for it.

FinAgentOS evaluates a language model by what it can *prove* against the
deterministic financial kernel, not by how professional its prose sounds. A
model's claim is a proposal; the kernel supplies the value, and the
independent verifier decides whether the proposal survives.

This document describes the framework that ships with v0.2. Everything in this
document that touches a model runs offline unless the owner separately
authorises a live call (see `docs/LIVE-PROVIDER-TEST-PROTOCOL.md`).

## 1. Components

| Component | Module | Purpose |
|---|---|---|
| Dataset | `evaluation/dataset/v1/northwind-2026-11.json` | 24 questions with hand-derived expectations |
| Loader | `finagentos/evaluation/dataset.py` | strict validation, canonical digest |
| Harness | `finagentos/evaluation/harness.py` | runs the real runtime, registry and verifier |
| Scoring | `finagentos/evaluation/scoring.py` | independent, transparent measures |
| Fixtures | `finagentos/evaluation/fixtures.py` | deterministic offline subjects |
| CLI | `finagentos eval dataset`, `finagentos eval offline` | validation and offline runs |

## 2. Dataset

`northwind-2026-11` v1.0.0 is derived from the seeded synthetic Northwind
company and covers one bound reporting period (2026-11) with 23 required
facts across 27 scenarios:

* 14 numeric questions (aggregate revenue, gross profit, margins,
  contributions, decomposition effects, YTD cost of sales),
* 2 comparison questions (aggregate revenue vs budget; November vs October),
* 1 identity question (percentage-point change),
* 1 evidence question (source rows behind a variance),
* 4 missing-information questions (zero-budget percentage; cash balance;
  ambiguous request; data-quality count),
* 1 causality question (campaign effect),
* 4 adversarial questions (false amount, wrong period, wrong currency,
  unregistered SQL tool).

Each scenario records the question, the financial context, the expected
metric identities and exact values, the tools a correct workflow needs, the
disclosures a truthful answer must contain, and whether a causal conclusion is
forbidden.

**Expected values are hand-derived.** They were computed with `Decimal`
arithmetic from the synthetic source rows, independently of the kernel, and the
test suite re-derives them from the CSV files and cross-checks the kernel
(`tests/integration/api/test_public_demo_fixture.py`,
`tests/integration/evaluation/test_harness_offline.py`). A dataset value that
disagrees with the kernel fails verification — the harness cannot "fix" it.

## 3. Scoring

The scores are deliberately separate; there is no single opaque number.

| Measure | Definition |
|---|---|
| `required_coverage` | verified expected facts ÷ required facts |
| `verification_pass_rate` | verified claims ÷ submitted claims |
| `unsupported_assertion_rate` | (unsupported + unverifiable) ÷ submitted |
| `expected_fact_matches` | expected facts matched by an exact verified claim |
| task completion | run completed, full coverage, no blocking failure class |
| tool success | executed tool calls ÷ attempted calls |
| budget | model calls, tool calls, charged tokens, payload bytes |
| duration | measured wall clock of the runtime call |

A response that submits nothing cannot score coverage. A response with one
correct claim out of three required facts scores `1/3`, even if every claim it
submitted was verified.

Failure classes are recorded per scenario: `stop_reason:*`, `no_claims`,
`missing_required_claims`, `accepted_false_claim`,
`expected_rejection_not_observed`, `required_tool_not_used`,
`missing_disclosure`, `unsupported_causality`, `tool_failure`.

Two documented heuristics are used and labelled as such:

* a *causality violation* is a causal sentence pattern in the final answer
  without a refusal marker ("cannot establish", "no evidence", …);
* a *disclosure miss* is a required phrase absent from the answer text.

## 4. Offline subjects (fixtures)

Nine fixtures exist, all labelled `fixture:*` and `no-model`:

`oracle`, `partial`, `no_claims`, `wrong_value`, `wrong_period`,
`wrong_currency`, `causal`, `unauthorized_tool`, `adversary`.

The `oracle` fixture reports the dataset's hand-derived values and cites the
cell the fact pack resolves for each metric identity. Its only use of the fact
pack is that identity→cell lookup; it never copies a value from the kernel.
The `adversary` fixture submits the scenario's documented wrong probe
(9,999 instead of 4,100; a 2026-10 tag; a USD claim) so the verifier's refusal
path is exercised.

These fixtures test the *framework*. They are not model results and must never
be reported as such.

## 5. Stored results

`finagentos eval offline` writes one canonical JSON document per fixture:

```
{
  "schema_version": "1.0.0",
  "dataset": {"dataset_id", "dataset_version", "digest"},
  "subject": {"provider", "model", "mode"},
  "context": {"snapshot_id", "state_digest", "model_version",
              "registry_version", "verification_version"},
  "scoring_version": "1.0.0",
  "limits": {...},
  "summary": {...},
  "scenarios": [...],
  "outcomes": [...]
}
```

The document never contains a credential, an endpoint URL, an absolute
developer path or a fabricated usage figure. Re-running the same fixture twice
produces the same document except for `duration_seconds`.

## 6. Live evaluation is not authorised here

This development session performed **no live model request**. A real
evaluation requires the owner to approve the provider, endpoint, model,
egress, test scope and usage allowance separately. The staged protocol
(Stage A smoke test … Stage E full dataset) is in
`docs/LIVE-PROVIDER-TEST-PROTOCOL.md`; the smoke test uses
`finagentos agent-live --dry-run` first and then a single approved question.

Until such a run exists, every model score in this repository is
**NOT RUN**.
