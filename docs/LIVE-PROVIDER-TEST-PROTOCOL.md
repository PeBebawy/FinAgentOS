# Controlled live-model test protocol (owner authorisation required)

Status: **prepared, not executed**. No hosted provider request was made in the
v0.2 review session. Adapters were exercised with injected fake transports
(`tests/unit/agent/test_live_provider_configuration.py`). A live run is an
owner decision and uses a separate CLI path, never the browser API.

## 0. Non-negotiable preconditions

- Synthetic Northwind demo data only. No employer or personal data.
- Owner approves the exact endpoint, model and data fields below in writing.
- Credentials are supplied through the process environment; never pasted into
  the conversation, a file, the browser, an audit record or a prompt.
- The web API keeps returning `E_LIVE_PROVIDER_DISABLED`; live execution is
  only reachable through `finagentos agent-live --confirm-live`.

## 1. Exact approved endpoint

| Provider | Endpoint (fixed) | Egress |
|---|---|---|
| `ollama` | `http://127.0.0.1:11434/v1/chat/completions` | loopback only |
| `nebius` | `https://api.studio.nebius.ai/v1/chat/completions` | external, explicit approval |
| `openai_compatible` | `FINAGENTOS_LIVE_BASE_URL` + `/chat/completions`; https only, no query/fragment/userinfo | external, explicit approval |

The endpoint is fixed when the adapter is constructed. Neither the model nor
a browser request can supply or change a URL; redirects are refused.

The RC1 live validation used `openai_compatible` with
`FINAGENTOS_LIVE_BASE_URL=https://api.tokenfactory.nebius.com/v1`. The built-in
`nebius` provider id still resolves to the older `api.studio.nebius.ai` host;
use the explicit base URL for the validated configuration.

## 2. Model identifier and required capabilities

- `FINAGENTOS_LIVE_MODEL` must name the approved model exactly.
- Required: native tool calling (`tools` + `tool_choice`) and JSON object output
  (for a tool-free request), and (for hosted) usage reporting. The adapter
  never sends `response_format=json_object` together with native tools: the
  tested hosted configuration returned no tool call when both were set. A
  prose reply after tool execution is not accepted; the runtime may spend at
  most one bounded, tool-free JSON-mode finalisation call.
- If the model lacks tool calling the adapter refuses before any request.
- Do not download models. For Ollama, the model must already be present in the
  local store and be named explicitly.

## 3. Data fields transmitted

Only what the bounded tool loop produces:

- the user's financial question text (max 4,000 characters);
- the system prompt and the bounded tool schemas (ten read-only tools);
- tool observations returned by the kernel: P&L lines, variance rows,
  contribution rankings, decompositions, data-quality summaries and source
  row identifiers/amounts/dimensions for the selected snapshot;
- the snapshot id, period, currency and comparison basis.

Never transmitted: API keys, session token, filesystem paths, SQL, the
workspace database, report files, or any credential-shaped value.

## 4. Credential handling

- `FINAGENTOS_API_KEY` is read from the environment at construction.
- It is sent only in the `Authorization` header to the fixed endpoint.
- `repr`, `describe_live_provider()`, error messages and audit records omit it.
  Provider response bodies are never copied into an error message or the audit
  record; only allowlisted diagnostics (error kind, HTTP status, retryability,
  transport/response flags, elapsed time, usage-unknown) are recorded.
- `/api/v1/providers` exposes only `configured`, model id, endpoint host and
  limits — never the key.

## 5. Execution limits (cannot be raised by the model or the browser)

| Limit | Ceiling | Env override (tighten only) |
|---|---|---|
| Model calls | 8 | `FINAGENTOS_LIVE_MAX_MODEL_CALLS` |
| Tool calls | 20 | `FINAGENTOS_LIVE_MAX_TOOL_CALLS` |
| Charged tokens | 32,000 | `FINAGENTOS_LIVE_MAX_TOKENS` |
| Wall clock | 120 s | `FINAGENTOS_LIVE_MAX_WALL_SECONDS` |
| Tool payload | 256 KiB | fixed |
| Cumulative payload | 2 MiB | fixed |
| Provider response body | 2 MiB | fixed |
| Retries | 2 | fixed |

## 6. Expected correct financial answers (Northwind, 2026-11)

| Metric | Actual | Budget | Variance | Variance % | Favourability |
|---|---|---|---|---|---|
| Revenue (total) | 48,100.00 | 44,000.00 | +4,100.00 | 9.32 % | favourable |
| Gross profit | 37,535.00 | 33,000.00 | +4,535.00 | 13.74 % | favourable |
| Operating result | −22,085.00 | −23,000.00 | +915.00 | 3.98 % | favourable (loss narrowed) |
| Gross margin | 78.04 % | 75.00 % | +3.04 pp | — | favourable |

A correct live answer must repeat these values with the same identity; a
statement that the operating result is "profitable" is wrong even though its
variance is favourable. Total revenue is now a verifiable monthly aggregate
(`aggregate:pnl:month:revenue:2026-11:actual_vs_budget`) with distinct
`:actual`, `:comparison`, `:variance` and `:variance_pct` cells, so it must not
be presented as a single leaf account.

## 7. Deliberately misleading claims

Run each and confirm the independent verifier's verdict:

1. "Revenue variance was EUR 4,100, which is 13.67 % over budget." → the number
   is right, the percentage is another account's; must be unsupported
   (`value_mismatch` or metric ratio mismatch).
2. "Operating result was EUR 22,085 profit." → sign/identity mismatch,
   unsupported.
3. "Gross profit was USD 37,535." → `currency_mismatch`, unsupported.
4. "Revenue was EUR 4,100." → `value_mismatch` (variance reported as actual).
5. "Revenue beat budget because the partner campaign worked." → hypothesis,
   `not_machine_verifiable`, never verified.

## 8. Independent verification

- Every numeric claim is checked against the authenticated fact pack of the
  selected snapshot; the fact-pack digest and verifier version are reported.
- Only machine-verified claims count as `verified`. The run summary must never
  describe the whole response as verified.
- Compare the run's `verification.fact_pack_digest` with the API
  `/overview`/`/pnl` snapshot digest for the same snapshot.

## 9. Failure handling

| Situation | Expected behaviour |
|---|---|
| No confirmation flag | exit 3, `E_LIVE_CONFIRMATION` |
| No provider/model configured | exit 3, `E_LIVE_CONFIGURATION` |
| External endpoint without egress approval | exit 3, "egress is not enabled" |
| Missing key for hosted endpoint | exit 3, `FINAGENTOS_API_KEY` required |
| Auth/rate limit/5xx/timeout | `ProviderError` mapped to a stop reason; retries bounded to 2 |
| Provider failure | Every attempt is in `provider_attempts` with kind, HTTP status, retryability, `transport_invoked`, `response_received`, elapsed time and usage-unknown; the raw body is not recorded |
| Oversized response (> 2 MiB) | refused at the transport boundary before parsing; the status of an oversized error response is still recorded |
| Redirect | refused; no second host is contacted |
| Budget exhausted | `budget_exhausted`; no partial answer presented as verified |
| Model proposes an unregistered tool | rejected, never executed |

## 10. Reported token consumption

The audit record and CLI output report: model calls, failed model calls, tool
calls, charged tokens, reserved tokens, reported input/output tokens,
unknown-usage calls, retries, payload bytes and elapsed seconds. If a provider
omits usage, `unknown_usage_calls` increases and the reserved estimate stays
charged. `charged_tokens` is the internal budget charge, not a confirmed
provider bill; a failed attempt is recorded as unknown usage, never as zero
cost. The run's elapsed time is measured after the last unit of work, not at
dispatch.

A genuine live run records actual UTC start/finish timestamps and generates a
unique request id and session id; the derived run id and audit filename are
therefore unique, and an existing differing record is never overwritten.
Offline demo/API fixtures keep their fixed clock and timestamp so their audit
output stays deterministic.

## 11. Procedure

### Hosted (example: Nebius)

```sh
export FINAGENTOS_LIVE_PROVIDER=nebius
export FINAGENTOS_LIVE_MODEL=<approved-model-id>
export FINAGENTOS_LIVE_EGRESS=enabled
export FINAGENTOS_API_KEY=<from the owner's secret store, never this file>
export FINAGENTOS_LIVE_MAX_MODEL_CALLS=4
export FINAGENTOS_LIVE_MAX_TOKENS=12000

.venv/Scripts/python.exe -m finagentos agent-live \
  --path finagentos-workspaces/northwind-demo \
  --snapshot snap-2026-11-f205a5f6b07c \
  --period 2026-11 \
  --question "How did revenue and gross profit perform against budget?" \
  --confirm-live --format json
```

### Local alternative (Ollama)

```sh
# The model must already exist locally; this protocol never downloads one.
export FINAGENTOS_LIVE_PROVIDER=ollama
export FINAGENTOS_LIVE_MODEL=<installed-model-id>
.venv/Scripts/python.exe -m finagentos agent-live \
  --path finagentos-workspaces/northwind-demo \
  --snapshot snap-2026-11-f205a5f6b07c \
  --period 2026-11 \
  --question "How did revenue perform against budget?" \
  --confirm-live --format json
```

Unset the variables afterwards (`unset FINAGENTOS_API_KEY ...`) so later
processes return to the offline default.

## 12. Post-run checklist

- [ ] Endpoint and model match the approval.
- [ ] `stop_reason == completed`.
- [ ] Verified facts match section 6.
- [ ] Misleading claims from section 7 are unsupported/unverifiable.
- [ ] No credential appears in output, audit file or logs.
- [ ] Token and call counts are recorded and within the limits.
- [ ] Audit file written under `<workspace>/logs/agent-runs/`.
- [ ] Owner reviews and decides whether the adapter is "live-tested".
