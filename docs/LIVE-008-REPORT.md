# LIVE-008 engineering report — agent intelligence and execution optimization

Status: **implemented and verified offline; owner live smoke test NOT RUN.**
No live provider request, credential access, network probe, commit or push was
performed. All financial values below are synthetic Northwind test expectations.

## 1. Confirmed root causes

1. No aggregate financial metric existed in the tool set or the fact pack.
   `get_pnl` exposed revenue only as four leaf lines; `get_budget_variance` was
   leaf-oriented. A correct "total revenue vs budget" claim could not be formed
   or verified. This explains the repeated P&L retrieval and unknown-account
   calls in LIVE-005/006/007.
2. `compare_periods` advertised `budget_vs_actual` in its schema but the
   implementation refused it. The model retried the documented-but-unsupported
   operation (LIVE-007 `E_TOOL_UNSUPPORTED_COMPARISON`).
3. Tool descriptions did not distinguish aggregate metrics from leaf accounts,
   actual-vs-budget from prior-period comparison, or compact retrieval from a
   full P&L dump.
4. Finalization was reactive only (prose after a tool turn). No coverage check,
   no final-answer token reserve, no proactive stop after the requested facts
   were observed. Large repeated payloads consumed the token allowance before a
   structured answer was reached.
5. Budget exhaustion recorded a free-text detail but not the exhausted
   dimension in the audit record.
6. `financially_answered` meant "at least one verified fact", which cannot
   distinguish a complete two-part answer from a partial one.

## 2. Architecture before and after

Before: model → leaf P&L / variance tools → large payloads → prose →
one tool-free JSON finalization (often never reached).

After: model → `get_financial_metric` (compact aggregate, authenticated cells)
→ proactive coverage check → tool-free structured finalization with a reserved
token allowance → independent verification → conservative coverage
classification. Identical calls are executed once. Complex investigations
retain all existing tools and multiple calls.

## 3. Implementation changes

- Kernel: `section_total`, `cost_of_goods_total`, `operating_expenses_total`;
  `aggregate_metric` supports `cogs` and `opex` with cost-type favourability;
  `AggregateMargin.favourability`.
- Fact pack: canonical monthly aggregate cells for all periods and canonical
  monthly margin cells (`aggregate:pnl:month:...`, `aggregate:margin:month:...`),
  recomputed from the authenticated kernel snapshot. `cogs`/`opex` added to
  window metrics. Distinct from every leaf/P&L/window identity.
- Agent: new `get_financial_metric` tool; explicit metric/account/comparison
  descriptions; `get_window_summary` enabled; `compare_periods` schema narrowed.
- Runtime: final-answer reserve, proactive coverage finalization, duplicate-call
  references, prompt version 1.2.0, exhausted-dimension persistence,
  finalization reason persistence.
- Coverage module (`agent/coverage.py`): recognised aggregate requirements,
  verified-claim-only completion (`complete`/`partial`/`undetermined`).
- Response/CLI: `financially_complete`, `answer_status`, `coverage`; existing
  `financially_answered` preserved.
- Audit: `detail`, `budget_dimension`, `finalization_reason`, `coverage`.
- Evaluation: dataset Q02/Q03 now expect the aggregate revenue identity; added
  Q25 YTD cost of sales, Q26 ambiguous request, Q27 data-quality count; summary
  adds internal token total, containment attempts and exhaustion count.

## 4. Metric tool design

`get_financial_metric(metric, period)` supports `revenue`, `cogs`,
`gross_profit`, `opex`, `operating_result`, `gross_margin`, `operating_margin`.
It returns actual, budget, absolute variance, relative variance (or explicit
reason), favourability (where meaningful), currency, unit, period, canonical
metric identity, account identity, comparison basis, availability limitations,
evidence row ids and a `cells` map with the exact cell key/identity/unit/basis/
direction each claim must cite. Leaf account codes are refused with a pointer
to `get_budget_variance`; missing values are `null`, never zero.

## 5. Evidence and claim identities

Amount metrics: `aggregate:pnl:month:<metric>:<period>:<labels>` with
`:actual`, `:comparison`, `:variance`, `:variance_pct`.
Margins: `aggregate:margin:month:<kind>:<period>:<labels>` with `:actual`,
`:comparison`, `:difference`. The verifier independently checks identity,
account, period, currency, unit, basis, direction, value tolerance and evidence.

## 6. Completion and coverage semantics

Requirements are recognised only for documented aggregate questions; leaf,
driver, prior-period and open-ended questions are `undetermined`. Complete
coverage requires a verified actual and, when asked, a verified variance (or
margin difference), plus a verified percentage when explicitly requested. One
verified fact never completes a multi-part question. Exhausted runs are
`resource_exhausted`, never successful.

## 7. Finalization strategy

Before each investigation call the runtime computes the next-call estimate and
the tool-free finalization estimate. It reserves the finalization call; if the
next call would consume the reserve it either finalizes from existing
observations or stops as `budget_exhausted` with the dimension recorded. When
`get_financial_metric` observations cover the recognised requirements, tools
are withdrawn and the next call must emit the structured answer. Tool calls
during the tool-free turn are refused, not executed.

## 8. Context and budget optimization

Compact metric payload (~2.5 KB instead of 8–10 KB P&L/variance payloads).
Identical requests are executed once; repeats receive
`duplicate_of_call_id` + `result_sha256` and a small payload. Tool-schema bytes
are included in the conservative token estimate. All caches/references are
scoped to one bound workspace, snapshot, period, metric and comparison.

## 9. Offline evaluation (oracle fixture, not model performance)

24 honest scenarios, 23 required facts: task completion 24/24, required
coverage 1.0, verification pass 1.0, unsupported rate 0.0, 44 model calls,
20 tool calls, 109,623 tool payload bytes, 248,151 internally charged tokens,
0 budget-exhausted scenarios. Live latency/accuracy/tokens are NOT measured or
claimed.

## 10. Regression results (actual)

- Full suite: `998 passed` (two consecutive clean runs).
- Agent subset: `162 passed`.
- Ruff check: PASS. Ruff format: PASS. Mypy: 130 source files, no issues.
- Frontend: NOT RUN (no frontend contract changed; response payload is additive).
- Live provider smoke test: NOT RUN (owner action).

One earlier full-suite invocation showed a single transient failure under load;
it did not reproduce in two subsequent full runs or repeated property runs.

## 11. Changed files

See `git status`/`git diff --stat`: 20 source/doc files, 3 new files
(`agent/coverage.py`, two test modules), dataset and four test updates.

## 12. Compatibility

Response gains additive fields (`financially_complete`, `answer_status`,
`coverage`); `financially_answered`, claim schemas, verifier, tool envelope,
audit shape and API routes remain backward compatible. Registry version 1.2.0,
prompt version 1.2.0.

## 13. Remaining limitations

- Coverage recognises only documented aggregate task types; complex intent is
  reported `undetermined` rather than guessed.
- Monthly aggregates require every leaf of the section; a missing leaf makes
  the total unavailable (honest, but limits some periods in the demo).
- No semantic causal verification, no live benchmark, no frontend change.
- The token estimate remains a conservative byte heuristic, not provider
  tokenisation.

## 14. Owner validation commands

```sh
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m ruff check src tests
.venv/Scripts/python.exe -m ruff format --check src tests
.venv/Scripts/python.exe -m mypy src
```

## 15. Recommended live smoke test

Use the synthetic Northwind workspace, the approved Nebius model, and the
existing live gate. Keep the documented ceilings; do not raise them.

```sh
export FINAGENTOS_LIVE_PROVIDER=nebius
export FINAGENTOS_LIVE_MODEL=deepseek-ai/DeepSeek-V4.1-Flash-1017
export FINAGENTOS_LIVE_EGRESS=enabled
export FINAGENTOS_API_KEY=<owner secret store>
.venv/Scripts/python.exe -m finagentos agent-live \
  --path finagentos-workspaces/northwind-demo \
  --snapshot snap-2026-11-f205a5f6b07c \
  --question "What was total revenue in November 2026, and how did it compare with budget?" \
  --confirm-live
```

Expected verified answer: actual EUR 48,100, budget EUR 44,000, variance
EUR +4,100, relative variance 9.32% (favourable), identity
`aggregate:pnl:month:revenue:2026-11:actual_vs_budget`. Success means
`answer_status=complete_verified`, two model calls, one targeted metric call.
