# FinAgentOS Agent Runtime (B10)

Status: B10 implemented and offline-tested. No live model provider was
invoked, no credentials were read, and no external request was made during
implementation. The runtime is the model-independent layer that turns a user
financial question into a trust-labelled answer: controlled read-only tools,
bounded execution, and independent deterministic verification of every
numeric claim.

## 1. Trust model in one paragraph

The financial kernel remains the only producer of financial numbers. The
model may propose tool calls, interpretations and *typed claims*, but it
cannot compute a value, assign a verification status, change the workspace,
snapshot, provider, endpoint or tool set, or write anything. The application
opens a genuinely read-only SQLite connection (`mode=ro` plus
`PRAGMA query_only = ON`), verifies the stored snapshot digest and the
per-cell evidence lineage, and passes the agent a narrow `FinancialContext`
protocol. The agent package cannot import `finagentos.data`, `ingest` or
`report`; an AST architecture test enforces that. Only
`finagentos.agent.providers` may open a socket.

## 2. Package layout

```
src/finagentos/agent/
  types.py        request, session, scope, tool call/result, metadata
  errors.py       stable error codes, stop reasons, budget dimensions
  budget.py       the single budget governor
  context.py      the read-only FinancialContext protocol
  registry.py     ToolSpec, strict argument validation, bounded output, dispatch
  tools.py        the documented read-only financial tools
  runtime.py      the bounded tool-calling loop
  response.py     safe final answer (verified facts vs. non-facts)
  audit.py        secret-free run audit record
  providers/
    base.py             provider-independent protocol and message types
    fake.py             deterministic scripted/callable providers
    http.py             bounded transport, endpoint policy, redirect refusal
    openai_compatible.py Ollama and hosted OpenAI-compatible adapters
src/finagentos/app/agent_service.py
  trusted binding: read-only open, digest/fact-pack verification, context
  implementation, session construction, post-run audit/ledger persistence
src/finagentos/kernel/period_compare.py
  the exact cross-period comparison (the agent never computes it)
src/finagentos/demo/agent_demo.py
  the seven-question offline demonstration
```

## 3. Runtime loop

`AgentRuntime.run(request, session, context, provider)` performs:

1. validate the request and immutable session;
2. prove the context's workspace, snapshot, digest, period, currency and
   comparison basis equal the session scope (a mismatch aborts before a
   single financial value or provider call is exposed);
3. re-verify the stored snapshot (`assert_trusted`);
4. build the permitted tool definitions from the versioned registry;
5. call the provider with a byte-based token reservation and an output limit;
6. validate each proposed tool call and execute only a registered, read-only
   tool; feed back a bounded result or a structured refusal;
7. stop on repeated identical calls, three consecutive refusals, any budget,
   cancellation, timeout or provider error;
8. parse the final structured answer into typed claims; malformed or
   status-forging claims are rejected as data;
9. verify the accepted claims with the authenticated fact pack via
   `verify_claims_authenticated`;
10. build the safe response and a secret-free audit record.

No recursion, self-spawning, dynamic import, `eval`, arbitrary SQL, path,
filesystem or shell surface exists. Dispatch is a fixed name lookup in a
tuple of known specifications.

## 4. Registry and tool schemas

Registry manifest version `1.2.0`; each tool has an explicit schema version
`1.0.0`, a purpose, an input schema, an output-schema identifier, a bounded
payload size and `read_only: true`. The manifest never contains the handler.

| Tool | Arguments | Returns |
|---|---|---|
| `get_financial_metric` | `metric`, `period?` | one compact authenticated monthly aggregate: actual, budget, variance, percentage (or reason), favourability, unit, metric identity and the exact claim cells |
| `get_pnl` | `period?`, `section?` | P&L lines with actual/budget, unavailable reason, formula and evidence ids |
| `get_budget_variance` | `period?`, `account?`, `min_abs?` | exact leaf-account variance, percentage (or `null` + `zero_budget`), favourability, basis and lineage |
| `get_cost_drivers` | `period?`, `account?`, `threshold?`, `top_n?` | ranked signed contributions, materiality threshold, reconciled other row, total variance, residual |
| `get_variance_decomposition` | `period?`, `account` | rate, volume, unexplained, rounding residual, driver assumption ids |
| `compare_periods` | `metric`, `period`, `prior_period`, `basis` | both exact actual values and their kernel-computed difference; a budget basis is refused |
| `get_data_quality` | `period?` | accepted/warning/blocked counts, reason counts, unavailable values with reasons, limitations |
| `get_source_evidence` | exactly one of `cell_key`, `contribution_id` | bounded lineage and source rows (row id, account, period, batch, exact amount, source digest, dimensions) |
| `get_window_summary` | `metric`, `window` | one authenticated YTD/QTD/rolling aggregate |
| `verify_claim` | `claim` | the independent verdict for that one typed claim |

Validation refuses unknown tools, unknown keys, missing required keys, wrong
types, invalid periods, values outside documented ranges, identifier strings
containing control characters or SQL/path/code fragments, binary floats,
forged verification status fields and oversized requests. A tool response
larger than its limit is paginated by trimming `items`, with
`complete: false` and `omitted_records`; totals computed from the full data
are preserved. A payload that cannot be reduced without losing meaning is
refused as `E_TOOL_PAYLOAD_TOO_LARGE`, never silently truncated.

## 5. Budgets and timeouts

Defaults (verified against `docs/ARCHITECTURE.md` §9.2):

| Limit | Default | Exhaustion stop reason |
|---|---|---|
| tool calls | 20 | `budget_exhausted` (`tool_calls`) |
| model calls | 8 | `budget_exhausted` (`model_calls`) |
| wall clock | 120 s | `budget_exhausted` (`wall_clock`) |
| tokens (prompt+completion) | 32 000 | `budget_exhausted` (`tokens`) |
| per-tool payload | 256 KiB (registry limits are lower) | `budget_exhausted` (`tool_payload`) |
| cumulative tool payload | 2 MiB | `budget_exhausted` (`cumulative_payload`) |
| retries | 2 | `budget_exhausted` (`retries`) |

The governor uses an injectable monotonic clock. Timestamps never enter a
financial calculation or digest. Token accounting distinguishes reported
usage, estimated usage and unknown usage: a missing provider report is
recorded as unknown and still charged against the conservative estimate, so
an uncooperative provider cannot buy unlimited calls. No exact hard token or
monetary guarantee is claimed where the provider does not support one, and
no model pricing is invented. A deadline bounds the *provider call*; it
cannot forcibly interrupt arbitrary Python already executing inside a
provider or tool, and this document does not claim otherwise.

## 6. Providers

`Provider` is a small synchronous protocol:

```python
complete(ProviderRequest) -> ProviderResponse
```

with `name`, `model_id`, `capabilities` and `requires_egress`. A
`ProviderResponse` carries a provider-neutral turn (content, tool calls,
proposed claims), optional `TokenUsage`, the model id and a SHA-256
fingerprint of the parsed payload. A provider cannot execute a tool.

### Ollama (default, local-first)

```python
from finagentos.agent.providers import ollama_provider

provider = ollama_provider("llama3.2")   # http://127.0.0.1:11434/v1
```

Loopback only, no auth, no model download, no service start. Tool-calling
support is explicit (`supports_tool_calls=`); a model without it yields
`unsupported_capability` and no financial analysis is attempted.

### OpenAI-compatible / Nebius (hosted BYOK)

```python
from finagentos.agent.providers import nebius_provider

provider = nebius_provider(
    "your-model", api_key=os.environ["FINAGENTOS_API_KEY"], egress_confirmed=True
)
```

Construction requires both a non-empty key and explicit owner egress
confirmation. A non-loopback endpoint in
`OpenAICompatibleConfig(allow_external=False)` raises before any object can
make a request. The runtime additionally refuses an egress-requiring
provider when the session has `external_egress_enabled=False`, and tests
assert that no transport call is attempted in that case. The endpoint is
fixed by configuration; redirects are refused rather than followed, and the
transport refuses any URL that differs from the configured scheme/host/port.
The API key is sent only in the `Authorization` header, is excluded from
`repr`, and is redacted from provider error details. No Hermes credential
file is read or reused.

Request shape: `POST {base_url}/chat/completions` with messages, native tool
definitions, a deterministic `temperature: 0` and the reserved output limit.
Native tool calling and JSON mode are not combined: a tool-enabled request
sends `tools` with `tool_choice: "auto"` and no `response_format`, because
the tested hosted configuration returned no tool call when both were set.
JSON mode (`response_format={"type":"json_object"}`) is applied only to
tool-free requests. The final answer must be one JSON object with `answer`
and `claims`; individual claims are not validated by the adapter — the
verifier's schema gate owns that. When a tool-enabled turn returns prose
instead of that object, the adapter marks the turn unstructured and the
runtime may spend at most one bounded, tool-free JSON-mode finalisation
call, charged against the normal model-call budget. Prose is never treated
as an answer and is never executed as a tool call.

## 7. Independent claim verification

A claim carries `claim_id`, `claim_type` (fact/interpretation/hypothesis/
recommendation), `text`, an exact decimal `value`, `metric_identity`,
`account`, `period`, `currency`, `unit` (kind + power-of-ten scale),
`comparison_basis`, `direction` and evidence (`cell_ids`, `row_ids`).

The model-facing structured-answer contract is rendered at prompt-build time
from the authoritative parser definitions (`agent/contract.py`): the
`ClaimType`, `UnitKind`, `ComparisonBasis` and `Direction` enums and the
parser's required-field list. Prompt version `1.3.0` therefore cannot drift
from the code that validates the claims. The contract states that a numeric
statement must be `claim_type: "fact"`, that `value` is an exact decimal
string (never a JSON number), that `unit` carries both `kind` and `scale`, and
that `metric_identity`, `account`, `period`, `currency`, `comparison_basis`,
`direction` and `evidence.cell_ids` are copied from the supporting tool
`cells` entry. It includes one schema-valid generic example, contains no
snapshot amount and is present in every request, including the tool-free
finalization turn.

The runtime calls the existing verifier with the **authenticated** fact pack
built by `fact_pack_from_snapshot`; a model-supplied digest, status or
evidence reference is never trusted. The verifier applies its documented
schema, evidence, identity, value and text-scan stages. Only `fact` claims
can become `verified`; interpretations, hypotheses and recommendations are
never numerically verified. A model response that supplies a `status` field
is rejected as `forged_verification_status`.

The final response separates:

* `verified_facts` — rendered from typed fields and kernel values only;
* `unsupported_claims` / `unverifiable_claims` — with reason codes;
* `rejected_claims` — schema/status failures;
* `interpretations`, `hypotheses`, `recommendations` — model prose, labelled
  non-fact; model narrative containing an uncited monetary/percentage figure
  is omitted rather than published;
* `kernel_observations` — bounded tool-execution summary (authoritative
  kernel data, not model-verified prose);
* `data_quality_limitations`.

If no claim is verified the answer is still useful: the tool observations and
limitations remain, and `verified_count` is zero.

### Financial-answer coverage

A verified fact is not automatically a complete answer. The runtime derives a
small set of recognised aggregate requirements from the question (`revenue`,
`cogs`, `gross_profit`, `opex`, `operating_result`, `gross_margin`,
`operating_margin`, plus whether a budget comparison, the budget amount itself
and a percentage are asked for). An explicit "actual ... budget" enumeration
requires a separately verified budget claim; a bare "compare with budget"
requires the variance but not a separate budget claim. Questions naming a leaf
account, a driver, a period comparison or an open-ended investigation produce
no requirement and are reported as `undetermined` rather than guessed.

Coverage is evaluated only from independently verified claims:
`complete`, `partial` (with the missing roles listed, e.g. `revenue:budget`,
`revenue:variance`, `revenue:percentage`) or `undetermined`. The response
exposes `financially_answered` (at least one verified fact, kept for
compatibility), `financially_complete` (every recognised requirement verified)
and `answer_status` (`complete_verified`, `partial_verified`,
`verified_unscoped`, `evidence_retrieved`, `no_verified_claims`,
`resource_exhausted`, `cancelled`, `not_answered`). An exhausted run is never
reported as successful.

### Finalization and context efficiency

The runtime reserves room for a tool-free final answer before dispatching more
investigation. If the next call would consume that reserve, it either
finalizes from the observations already retrieved or stops as
`budget_exhausted` with the exhausted dimension recorded in metadata and audit.
When `get_financial_metric` observations already cover the recognised
requirements (including an explicitly requested budget amount and percentage),
tools are withdrawn and the next call must emit the structured answer. An
identical tool request is executed once; a repeat receives a compact
reference (`duplicate_of_call_id`, `result_sha256`) to the earlier authoritative
tool message instead of a second full payload. The provider protocol is
preserved: every original tool call still receives a tool message. The
structured-answer contract remains in the system prompt of the tool-free
finalization turn, so the model always sees the exact supported claim types
and required fields.

When every proposed claim fails the schema gate, the response summary says how
many claims were rejected before verification and that none were verified; it
never reports a rejected batch as "no claim proposed" or as verified.

## 8. Audit and persistence

The agent returns an immutable `AgentAuditRecord` (run id, request/session
ids, workspace/snapshot/digest, provider/model/prompt/registry/verification
versions, stop reason, tool traces with argument digests, provider call
digests and usage, claim ids/verdict ids, budget, containment counters). It
contains no prompt text, response body, credential or raw source data.

The agent never writes. `app.agent_service.persist_agent_run` is a separate
trusted action: it writes the audit JSON under
`<workspace>/logs/agent-runs/` and records only verifier-sealed,
authenticated claims through `ClaimLedger.record_verified_run`. Existing
claim ids are never overwritten, so re-running the demonstration cannot
rewrite history.

## 9. Privacy and egress

* Default configuration: no external provider; the deterministic demo and
  all tests use fakes or a loopback test server.
* Hosted access requires an explicit endpoint, an environment-supplied key,
  `egress_confirmed=True` at construction and
  `external_egress_enabled=True` on the session.
* Only bounded authoritative tool results travel in prompts — never full raw
  source files, database paths or unrelated workspace records.
* The model cannot change provider, endpoint, authentication, egress or the
  bound workspace.

## 10. Offline testing and demonstration

```bash
# targeted suites
python -m pytest tests/unit/agent tests/integration/agent tests/architecture

# the demonstration (creates the workspace if absent)
finagentos agent-demo --path agent-demo-workspace
finagentos agent-demo --path agent-demo-workspace --format json
```

The demonstration runs seven questions through a scripted fake provider
explicitly labelled `simulated`. It shows the question, tool calls, exact
tool results, proposed claims, independent verdicts, final safe response,
budget consumption and audit run id. Provider contract tests use scripted
bodies and a loopback `http.server`; no OpenAI, Nebius or Ollama request is
made.

## 11. Known limitations

* Passing simulated-provider tests does **not** prove compatibility with a
  particular live model. No live provider has been exercised.
* Python capability restrictions are not an operating-system sandbox. The
  read-only SQLite handle and the missing writer are real capability
  boundaries; they do not contain arbitrary code running in the same process
  if an attacker already controls that process.
* A provider deadline bounds the HTTP call, not arbitrary execution inside a
  provider implementation.
* Prompt injection is mitigated by construction (data is data; no
  registration/changing tools; read-only registry; bounded claims) but is not
  claimed to be universally solved.
* `compare_periods` supports actual-vs-prior comparison of a declared P&L
  line (account code, `gross_profit`, `operating_result`). Budget comparisons
  across periods are refused.
* Approval for confidential financial data, production use or a controlled
  live-model test remains with the owner. See `docs/B10-ACCEPTANCE.md`.
