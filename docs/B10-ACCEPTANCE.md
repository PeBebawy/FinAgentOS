# B10 Acceptance Matrix — Agentic Financial Runtime

> **Historical milestone record (superseded for the release decision).** RC1
> evidence, including the owner's full regression, 100,000-row import (28.70 s),
> packaging and live benchmarks, is in `docs/FINAL-RELEASE-AUDIT.md`.

Scope: FAOS-B10 only. B11 (API) and B12 (frontend) are out of scope and were
not started. No live AI provider was invoked, no external network request was
made, no credential was read, nothing was committed or pushed.

Evidence commands were executed in this session with the project interpreter
`.venv/Scripts/python.exe` on Windows. Results are the actual observed output.

## 1. Executed verification

| Command | Observed result |
|---|---|
| `python -m pytest -q tests/unit/agent tests/integration/agent tests/architecture tests/integration/test_snapshot_digest_compat.py` | 103 passed in 16.44 s |
| `python -m pytest -q tests/unit tests/integration tests/architecture tests/cli` | 504 passed in 56.63 s |
| `python -m ruff check src tests` | All checks passed |
| `python -m ruff format --check src tests` | 170 files already formatted |
| `python -m mypy src tests` | Success: no issues found in 170 source files |
| `finagentos agent-demo --path <tmp>` | 7/7 scenarios completed; 4 verified facts; 1 deliberately wrong claim unsupported |
| Full repository suite / 100 000-row benchmark | **NOT RUN** (reserved for the owner, per the task brief) |

## 2. Requirement matrix

Legend: PASS = implemented and exercised by executed tests; PARTIAL =
implemented with a stated limitation; FAIL = tested and failed; NOT RUN = not
executed; OUT OF SCOPE = another milestone.

### Phase 1 — Pre-agent trust boundary

| Item | Status | Evidence |
|---|---|---|
| v3 `value_reason` is covered by the snapshot digest | PASS | strict digest view; tampering detected end to end (`test_snapshot_digest_compat.py`) |
| Genuine pre-v3 snapshot keeps its historical digest | PASS | recorded data schema version 2 permits the legacy view; migration test still passes |
| Modified v3 reason cannot hide behind a recomputed legacy digest | PASS | `digest_matches_stored(..., recorded_schema_version=3)` refuses the legacy view |
| Digest-format compatibility derives from recorded metadata, not whichever hash matches | PASS | `recorded_data_schema_version` reads the persisted `schema_versions`; unreadable metadata fails closed |
| Downgrade attempt on a newly persisted snapshot is detected | PASS | `recompute_snapshot` does not return MATCH after a downgraded digest |
| Agent uses genuinely read-only SQLite (`mode=ro`, `query_only`) | PASS | `open_read_only_workspace`; `UPDATE`/`CREATE`/`DELETE` raise `OperationalError` in test |
| Agent cannot receive a writer, arbitrary SQL, shell, code execution, credentials | PASS | AST tests + fixed-parameter reader + explicit tool dispatch |
| Session bound to one workspace, snapshot, period, currency and comparison basis | PASS | `FinancialScope` validated; digest mismatch aborts before a provider call |
| Snapshot compatibility and evidence availability checked before facts | PASS | `open_agent_context` verifies digest, model version, datasets, authenticated pack and bound evidence |
| Untrusted snapshot returns explicit failure | PASS | `ContextTrustError` → run status `context_untrusted` |

### Phase 2 — B10.1 Agent runtime

| Item | Status | Evidence |
|---|---|---|
| Typed request/session/question/tool/claim/response/metadata/budget types | PASS | `agent/types.py`, `errors.py`, `budget.py` |
| No binary floats for financial values | PASS | tool payloads are canonical decimal strings; `ToolCall` refuses non-canonical JSON; verify schema rejects floats |
| Provider-independent execution | PASS | `Provider` protocol; runtime depends only on it |
| Deterministic fake providers | PASS | `ScriptedProvider`, `CallableProvider`; 7-question demo |
| Testable with no network, keys, local model or paid request | PASS | all agent tests use fakes or loopback test server |
| Bounded tool-calling loop with every documented stage | PASS | `AgentRuntime.run`; 21 runtime tests |
| Malformed model output, unknown tools, invalid arguments, repeated failures, missing claims, provider interruption | PASS | explicit stop reasons and structured refusals |
| No recursion or indefinite retries | PASS | model-call/tool-call/retry ceilings tested |

### Phase 3 — B10.2 Tool registry

| Item | Status | Evidence |
|---|---|---|
| Eight documented tools, stable names and versions | PASS | `test_registry_exposes_exactly_the_eight_documented_tools` |
| Purpose, typed input schema, output schema, payload limit, read-only flag | PASS | manifest asserted to expose no handler |
| `get_pnl` actual/budget, currency, period, evidence, unavailable reasons | PASS | demo and integration checks |
| `get_budget_variance` absolute value, percentage or explicit zero-budget reason, favourability, basis | PASS | `REV-PARTNER` zero budget: `variance_pct = null`, `zero_budget = true` |
| `get_cost_drivers` signed impact, threshold, rank, other row, total variance | PASS | demo q2 and ranking tests |
| `get_variance_decomposition` rate/volume/unexplained/residual/assumption ids | PASS | demo q4 |
| `compare_periods` explicit periods/basis; incompatible comparisons refused | PASS | supported comparison and unsupported basis tests |
| `get_data_quality` counts, reasons, unavailable values, limitations; zero ≠ unavailable | PASS | quality test |
| `get_source_evidence` bounded rows, amount, digest, dimensions; no paths or arbitrary files | PASS | evidence shape test |
| `verify_claim` uses authenticated FactPack and the independent verifier | PASS | fabricated value remains unsupported |
| Reject unknown tools, undocumented arguments, wrong types, SQL, paths, code, unsupported scopes, oversized requests | PASS | registry/adversarial tests |
| No unrestricted reflection/dynamic lookup | PASS | `test_registry_dispatch_is_explicit_not_reflective`, `test_registry_is_not_a_general_dispatch_surface` |

### Phase 4 — B10.3 Execution and budget governor

| Item | Status | Evidence |
|---|---|---|
| 20 tool calls / 8 model calls / 120 s / 32 000 tokens / 256 KiB / 2 MiB defaults | PASS | `test_default_limits_match_the_documented_architecture` |
| Central enforcement before dispatch | PASS | `governor.consume_*` order in runtime |
| Monotonic injected clock | PASS | `FixedClock` wall-clock test |
| Reported vs estimated vs unknown token usage | PASS | budget tests |
| Output-token reservation and provider output limit | PASS | `max_output_tokens` reserved and sent |
| Retry ceiling | PASS | retry-exhaustion test |
| Individual and cumulative payload limits | PASS | governor tests |
| Timeout/cancellation stops further work | PASS | cancellation, wall-clock, provider-timeout tests |
| Bounded output: pagination marked incomplete, totals preserved, no silent meaning change | PASS | registry bounding tests; unprintable payload refused |
| No claim of forcibly interrupting arbitrary Python | PASS | documented limitation |

### Phase 5 — B10.4 Ollama adapter

| Item | Status | Evidence |
|---|---|---|
| Explicit local endpoint, configurable model | PASS | `ollama_provider`, default loopback |
| Supported message/tool format, structured parsing | PASS | provider contract tests |
| Timeout, error normalisation, usage parsing | PASS | 14 contract tests |
| Loopback default; no auto-download, no auto-start | PASS | construction only; no lifecycle code |
| Model capability validation | PARTIAL | capabilities are explicitly declared (no probing); unsupported tool calling returns `unsupported_capability` |
| Actual Ollama model invocation | NOT RUN | not authorised in this session |

### Phase 6 — B10.5 OpenAI-compatible / Nebius adapter

| Item | Status | Evidence |
|---|---|---|
| Configurable provider id, endpoint, model; env-supplied key | PARTIAL | adapter and config support it; a live CLI path is intentionally not wired in B10 |
| Chat-completion schema, native tool calls, structured claims | PASS | contract tests |
| Usage metadata; configurable output/reasoning limits | PARTIAL | output limit implemented; no provider-specific reasoning controls |
| Unsupported capability handling | PASS | no request attempted |
| No hardcoded commercial model requirement | PASS | model is configuration |
| No Hermes credentials read or reused | PASS | no Hermes path or file referenced |
| Secrets never printed/persisted/logged | PASS | redaction test; audit contains no key/authorization |
| External access disabled by default; explicit owner egress | PASS | construction and runtime refusal; zero transport calls |
| Model cannot change endpoint/network/auth/egress/workspace | PASS | fixed policy + immutable session; redirects refused |
| Disabled external access makes no outbound request | PASS | `RecordingTransport.calls == 0` |
| Offline contract matrix (success/tool/invalid/auth/429/timeout/missing usage/malformed args/capability/size) | PASS | 14 scripted contract tests |
| Live Nebius/OpenAI request | NOT RUN | not authorised; no credits used |

### Phase 7 — B10.6 Independent claim verification

| Item | Status | Evidence |
|---|---|---|
| Typed claims with identity, value, unit/scale, evidence and text | PASS | existing `verify` package reused |
| Malformed claims rejected, not coerced | PASS | `incomplete_claim` test |
| Trusted context → authenticated FactPack → identity/evidence/value/text stages | PASS | runtime verification path |
| Verdict status decided only by the verifier | PASS | forged status rejected; fabricated value unsupported |
| Verified facts rendered from typed claims, not model prose | PASS | `response.py`; verified fact text template |
| Unsupported/unverifiable/interpretation/hypothesis/recommendation separation | PASS | adversarial and runtime tests |
| "Marketing caused revenue" not verified though variance is correct | PASS | causal-explanation test |
| Useful answer with zero verified claims | PASS | no-claims test; observations preserved |
| Audit persistence through a separate trusted service; agent holds no writer | PASS | `persist_agent_run`; architecture tests |
| Original verification results preserved; no overwrite | PASS | ledger idempotency test |

### Phase 8 — B10.7 Security and adversarial testing

| Item | Status | Evidence |
|---|---|---|
| Prompt injection in model text cannot register tools/change permissions | PASS | injection test; session scope unchanged |
| Tool misuse: unknown tool, SQL, code, filesystem, workspace change, forged status, oversized/malformed arguments | PASS | registry + adversarial tests |
| Budget exhaustion: model calls, tool calls, retries, wall clock, provider timeout | PASS | explicit stop reasons |
| Financial adversarial: wrong currency/period/account/scale/basis, fabricated evidence/rows, percentage-point confusion, duplicate ids | PASS | runtime + adversarial tests |
| Reused verdict against mutated payload | PASS | existing verifier claim-digest binding, exercised by ledger tests |
| Credentials absent from logs/audit; read-only tools cannot mutate; recomputation unchanged; verification policy not model-controlled | PASS | recompute MATCH after agent run; audit content test |
| Prompt injection universally solved | PARTIAL / not claimed | construction restricts specific capabilities only |

### Phase 9–10 — Demonstration and documentation

| Item | Status | Evidence |
|---|---|---|
| Deterministic seven-question demonstration with simulated provider | PASS | `finagentos agent-demo`; 7/7 scenarios |
| Shows question, tool calls, exact results, claims, verdicts, response, budget, audit id | PASS | CLI text and JSON envelope |
| Scripted provider clearly labelled simulated | PASS | output and JSON carry `scripted-fake (simulated; not a real model)` |
| No HTTP API or frontend | PASS (out of scope) | none created |
| Documentation updated | PASS | `docs/AGENT.md`, this matrix, `docs/CLI.md`, architecture status note |

## 3. Security findings

1. **Corrected — digest-format downgrade.** `digest_matches_stored` used to
   accept whichever of the current or legacy digest matched, so a modified
   v3 `value_reason` paired with a recomputed legacy digest was accepted by
   that function. Compatibility is now gated on the snapshot's *recorded*
   data schema version; v3 and later snapshots are checked strictly, while
   genuine pre-v3 snapshots still recompute to `match`. Seven focused tests
   cover genuine legacy, genuine v3, modified reason, forged legacy digest
   and end-to-end tamper detection.
2. **Verified — read-only capability.** The agent context uses the existing
   read-only SQLite handle; write/DDL statements are refused by the engine,
   and no writer is reachable from the agent package.
3. **Verified — egress refusal.** A hosted provider with session egress
   disabled performs zero transport calls; redirects are refused.

## 4. Remaining limitations and blockers before a controlled live-model test

* No live model (Ollama or hosted) has been invoked. Provider tests are
  contract tests against scripted bodies and a loopback server.
* A live test needs an owner-approved endpoint/model, an out-of-band key,
  explicit egress confirmation, and a review of the fields that would be
  sent. The runtime can already perform it, but compatibility and answer
  quality with a specific model are unproven.
* `compare_periods` supports actual-vs-prior comparison of declared P&L
  lines only; cross-period budget comparisons are refused.
* Approval for confidential financial data or production use is not granted
  by passing these tests.

## 5. Readiness for B11

The agent runtime, registry, governor, provider adapters, verification and
audit boundary are implemented and offline-tested. B11 (API/backend) was not
started. No claim is made that the agent is ready for confidential data or
production solely on the strength of these tests.
