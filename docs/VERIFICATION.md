# Verification model

How a numeric statement becomes `verified`, what coverage means, and what the
system refuses to claim. This describes the implementation in `1.0.0-rc.1`.

## Pipeline

```
source rows -> import (exact minor units) -> kernel computation
            -> persisted snapshot (content-addressed, digest-verified)
            -> authenticated fact pack (cells + windows)
            -> model proposes typed claims (no status)
            -> independent verifier (identity, evidence, value, text scan)
            -> safe response / report / ledger (verified vs unverified)
```

## Typed claims

A numeric claim carries:

- `claim_type` — only `fact` is numerically verified.
- `metric_identity` — the exact kernel identity.
- `account`, `period`, `currency`, `unit` (kind and scale), `comparison_basis`,
  `direction`.
- `evidence.cell_ids` — the exact authenticated cell(s).
- `value` — a canonical decimal string.

`interpretation`, `hypothesis` and `recommendation` claims carry text only and
are never rendered as facts.

## What the verifier checks

1. **Schema** — required fields, enum values, no forbidden status field.
2. **Authenticity** — the fact pack was built by the trusted builder and its
   digest matches.
3. **Identity** — account, period, currency, unit scale, comparison basis,
   direction and metric identity all agree with the cited cell.
4. **Evidence** — the cited cell exists in the authenticated pack.
5. **Value** — the claim value equals the cell value exactly (Decimal).
6. **Text scan** — a deterministic scan rejects an uncited extra figure, a
   currency attribution mismatch, a percentage-point versus percentage-level
   mismatch and a money figure claimed as a percentage.

A failure yields `unsupported`, `unverifiable` or `rejected` with a stable
reason code. None of them is ever promoted.

## Coverage

Coverage answers a different question from verification: *did the run answer
what was asked?*

- A recognised question yields one or more requirements (metric, comparison,
  budget, percentage, window family, contribution family, decomposition
  family).
- A requirement is satisfied only by a verified claim of the right family and
  the right account/period/target scope.
- Coverage is `complete`, `partial` or `undetermined`.

Undetermined is deliberate. A question outside the recognised task types — or a
multi-month question that must be answered by a window — is not reported as
complete. In Sprint 2 the following phrases are recognised as window tasks and
prevent premature finalisation after one month:
`two/three/four/six months`, `months to`, `month to date`, `last two/three/six
months`, `past months`, `previous months`, `trailing`.

## Period windows

- `ytd`, `qtd` and rolling 3/6/12 windows are computed by the kernel from the
  authenticated snapshot.
- A window identity includes its bounds, e.g.
  `aggregate:pnl:qtd:cogs:2026-10..2026-11:actual_vs_budget:actual`.
- A partial window publishes no ratio and no complete subtotal.
- The analyst must use `get_window_summary`; it must never sum monthly values
  itself. A window cell that does not exist is unsupported, not approximated.

## Typed answer kinds

Every run ends with one deterministic `answer_kind`:

| Kind | Meaning |
|---|---|
| `answer` | Completed, coverage complete, at least the required facts verified |
| `partial_answer` | Some verified facts, required coverage incomplete |
| `clarification_required` | Completed, no verified fact, model asked for a bounded clarification |
| `unsupported_request` | Completed, no verified fact, the workspace does not model the request |
| `unavailable_value` | Completed, the requested value is missing, not zero |
| `resource_exhausted` | A budget stopped the run |
| `provider_failure` | The provider failed |

Safety outranks completion: resource exhaustion and provider failure outrank
any verified fact; a model cannot relabel a failure as a clarification and
cannot relabel a verified answer as a clarification.

## Coverage vs benchmark score

Coverage is a product property. The benchmark score is a separate measurement
with its own dataset expectations. A run can have complete coverage and still
score below 100 on a benchmark item if, for example, it omits a required
disclosure. Conversely, a benchmark item can be marked incorrect because the
model used a different but internally consistent phrasing. The benchmark does
not modify or override coverage.

## What verification does not do

- It does not grade causal reasoning or qualitative prose.
- It does not prove the source data is true.
- It does not turn a missing value into zero, or a zero into missing.
- It does not guarantee that a model understood the question.
- It does not protect against a host-level attacker.

## Relevant tests

- `tests/integration/agent/test_agent_live_009_contract.py`
- `tests/integration/agent/test_agent_metric_coverage.py`
- `tests/integration/agent/test_agent_finalization_and_answer_kinds.py`
- `tests/unit/test_verify_text_boundaries.py`
- `tests/integration/evaluation/test_benchmark_v2.py`
- `tests/integration/evaluation/test_nordvik_generalization.py`
