# Security and data handling

This document states the trust boundary of FinAgentOS as implemented in the
`1.0.0-rc.1` release candidate. It is an application-level boundary, not a
cryptographic sandbox against an attacker who controls the host, the filesystem
or the Python process.

## Security objectives

1. The AI analyst cannot compute, alter or persist a financial value.
2. No numeric statement reaches a reader as `verified` without an independent
   check against an authenticated kernel result.
3. A live provider receives only the minimum evidence needed to answer and
   never a credential, database file or filesystem path.
4. The offline demo makes no external request.
5. Failures are typed and reported, never silently upgraded to success.

## Trust boundary

| Component | Trust | Capability |
|---|---|---|
| Kernel | trusted | computes financial values; no I/O to a model |
| Snapshot store | trusted, read-only for the agent | digest-verified cells |
| Fact pack | trusted if built from an authenticated snapshot | read-only evidence |
| Independent verifier | trusted | seals claim verdicts |
| Claim ledger | append-only | records claims, verdicts and reviews |
| Agent runtime | untrusted runner | orchestrates tools within ceilings |
| Model / provider | untrusted | proposes text and claims only |
| Imported data | untrusted content | values and descriptions, never instructions |

### Read-only agent tools

The analyst has nine registered tools, all read-only. There is no SQL, shell,
filesystem, network, plugin, dynamic-import or write tool, and no tool accepts
a path, URL or code. Dispatch is an explicit lookup in an immutable tuple of
known specifications; an unknown name is a structured refusal. Arguments are
validated for type, range, pattern, control characters and path/SQL/code
fragments before a handler runs. Float arguments are refused.

The runtime refuses a repeated identical call and stops after repeated
refusals, so a model cannot loop the workspace.

### Workspace and snapshot isolation

The agent context is bound to exactly one workspace, one snapshot, one period,
one currency and one comparison basis. `_validate_binding` refuses a context
whose identifiers or digest differ from the session scope. The read-only
database open uses SQLite `mode=ro` with `PRAGMA query_only=ON`, and the
workspace is marked so a writer cannot bind to it. The snapshot is re-verified
against its digest before any financial value is exposed.

### Exact monetary persistence

Authoritative money is integer minor units at rest and `decimal.Decimal` in
computation. No binary floating point is used for a financial value. A
`Decimal` serialises as a canonical decimal string, never a JSON float.

### Correct comparison identities

A claim must carry the same metric identity, account, period, currency, unit,
comparison basis and direction as the authenticated cell, plus the exact
evidence cell id. A value that matches a different identity is not verified.

### Append-only verification and review history

The claim ledger records runs append-only. A reviewer can annotate or reject a
claim; review cannot manufacture `verified`. The production verifier refuses a
caller-built fact pack, a legacy shared-row-set pack or a fabricated
verification result.

### No fabricated verified status

The model cannot supply a status field; such a claim is rejected. Only the
verifier creates `verified`, and only after a field-by-field identity check and
an exact value comparison.

## Secrets

- No API key, token, password or credential-shaped string is stored in source,
  tests, fixtures, logs or committed artefacts.
- The hosted adapter reads the key from the environment at runtime only.
  `OpenAICompatibleConfig` excludes the key from `repr`.
- Provider diagnostics never contain the raw request, response body, headers,
  provider prose or hidden reasoning. Only an allow-listed vocabulary and a
  SHA-256 request/response digest are recorded.
- Live authorisation files record the model, endpoint class and limits, never a
  key.

## External egress

- A provider that requires egress refuses to construct unless the owner
  explicitly confirms it. The runtime refuses any provider whose
  `requires_egress` is true when the session has not enabled external egress.
- `FINAGENTOS_LIVE_EGRESS=enabled` is the documented opt-in; the literal value
  `1` is rejected. Without the opt-in no request leaves the machine.
- The static demo and every offline command use no network. The generated
  bundle is asserted to contain no backend URL, provider host, `Bearer` token
  or `sk-` key.

## Resource ceilings

Per task the runtime enforces model-call, tool-call, token, wall-clock, per-call
payload and cumulative-payload ceilings, plus a retry ceiling. A repair turn is
charged like any other model call. A run that exhausts a budget stops with
`budget_exhausted` and is presented as `resource_exhausted`, never as a
financial success.

## Malformed model responses

A provider bad response is classified as invalid JSON, truncated output, empty
message, missing structured fields, invalid claim container, unsupported native
tool-call format, unexpected finish reason or oversized body. Malformed *final*
answers may receive one bounded, tool-free repair turn; truncation, oversized
bodies and unsupported tool formats are not repairable. The repair turn grants
no tools, synthesizes no value and preserves the same independent verification.

## Static demo

The static demo (`demo_site/dist`) is a precomputed fixture plus a static
bundle. It has no backend, no credential path and no external request. Reports
embedded in it are self-contained HTML with no script and no URL scheme.

## What this boundary does not protect against

- An attacker who controls the host, the database file or the Python process.
- A malicious change to the source before it is reviewed.
- Misconfiguration that enables egress to a hostile endpoint.
- The external truth of the source data itself: a digest proves consistency,
  not that an imported figure is factually correct.
- Semantic error in qualitative prose; it is labelled unverified, not proven.

## Reporting a concern

Do not include credentials or confidential data in a report. Reproduce the issue
against the synthetic demo or a synthetic workspace, and include the exact
command and the observed output.

## Verification performed

The security properties above are covered by the existing architecture and
integration suites plus the Sprint 2 additions:

- `tests/architecture/test_module_boundaries.py` — forbidden imports per layer.
- `tests/architecture/test_domain_boundaries.py` — no I/O in the domain.
- `tests/integration/api/test_static_bundle_isolation.py` — no backend, provider
  or credential in the static bundle.
- `tests/integration/agent/test_agent_finalization_and_answer_kinds.py` — typed
  failures, repair bounds and answer kinds.
- `tests/integration/evaluation/test_nordvik_generalization.py` — hostile
  description is data, not an instruction; probe never verifies.
