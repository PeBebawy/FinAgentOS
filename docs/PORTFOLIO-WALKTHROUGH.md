# FinAgentOS — interview walkthrough

A ten-minute demonstration script for a finance or AI engineering interview.
Everything described here is implemented in this repository; nothing is a
roadmap claim.

## 1. The business problem (60 s)

A controller asks a question — "why is operating result below plan?" — and gets
an answer with three numbers. Are they right? Which period? Which entity? Is
the cause proven or merely plausible? Today the analyst either rebuilds the
numbers by hand or trusts a fluent paragraph.

## 2. Why generic AI analysis is unreliable here (60 s)

A language model is good at language and bad at being an accounting system: it
will restate last quarter's figure, mix a budget variance with a prior-period
movement, drop a currency, or explain a variance with a story the data cannot
support. Numbers are checked for *arithmetic*, not for *identity*: 4,100 is a
correct number and a wrong answer if the question was about gross profit, or if
it is the account variance presented as the company total.

## 3. Deterministic calculation (60 s)

`finagentos demo` builds a synthetic company, imports actuals and budget,
computes November 2026, and writes the reports. Money is `Decimal` throughout;
the kernel is the only producer of financial values. The snapshot carries a
canonical digest, and `verify recompute` rebuilds it from stored inputs and
compares. Show: revenue 48,100, gross profit 37,535, operating result −22,085 —
and note that the 9.32 % revenue variance is the aggregate ratio, not the
subscription account's 13.67 %.

## 4. Independent verification (90 s)

A typed claim names its metric identity, account, period, currency, unit,
comparison basis, direction, value and evidence. The verifier compares every
one of those fields against the authenticated fact pack. Show the verification
centre: claim `agent-q1-variance` verified; claim `agent-q7-wrong`
(9,999 instead of 4,100) refused with `value_mismatch`. The model cannot mark
its own homework.

## 5. Evidence (60 s)

Open the evidence drawer on a P&L line: row ids, batch ids, source SHA-256 and
dimensions. That is the difference between "the dashboard says so" and "here is
the invoice line it came from".

## 6. Controlled model access (60 s)

The agent has eight read-only tools with typed schemas, a central budget
governor, no SQL, no shell, no filesystem and no network of its own. Live
provider calls require explicit environment configuration *and* a
`--confirm-live` flag, and `--dry-run` shows exactly what would be contacted
without contacting it. In this repository no live call was made.

## 7. How it assists an analyst (60 s)

Ask the scripted assistant "how did revenue perform against budget?" and show
the trail: tool call, kernel output, proposed claim, verification verdict,
final answer with references to unsupported or unavailable information.

## 8. What is actually implemented

* v0.1 financial core: exact-decimal kernel, SQLite persistence, CSV/XLSX
  ingest, P&L, variance, contribution ranking, rate/volume decomposition,
  verification ledger, reports, CLI, independent recomputation.
* B10 agent runtime with eight read-only tools, scripted and provider
  adapters, audit records, adversarial tests.
* B11/B12 local FastAPI + React workspace (eleven views, light/dark, responsive).
* Day 2: AI evaluation framework with a 24-question versioned dataset and
  transparent scoring; a static, backend-free public demo generated from the
  real kernel and verified to make no backend or provider request.

## 9. What remains experimental or unproven

* No language model has been scored yet; the harness is ready, the smoke test
  needs owner authorisation.
* The public demo shows precomputed values only; browser-side verification is
  deliberately not claimed.
* Advanced FP&A (forecasting, cash flow, scenarios, Excel round-trip) is v0.3
  scope and not implemented.
* The 100 k-row import benchmark currently exceeds its 120 s gate on the
  development machine; that is an open item, not a marketing claim.

## 10. How a reviewer reproduces it

```powershell
# financial core + report
.\.venv\Scripts\python.exe -m finagentos demo --workspace artifacts\demo

# scripted agent demonstration (no model)
.\.venv\Scripts\python.exe -m finagentos agent-demo --path artifacts\agent-demo

# local workspace
.\.venv\Scripts\python.exe -m finagentos ui --root finagentos-workspaces

# static demo (no backend, no model)
cd web; npm ci; npm run build:demo; cd ..
.\.venv\Scripts\python.exe -m finagentos public-demo
.\.venv\Scripts\python.exe -m http.server 4173 --directory demo_site\dist

# evaluation dataset (offline fixtures, not model results)
.\.venv\Scripts\python.exe -m finagentos eval dataset
.\.venv\Scripts\python.exe -m finagentos eval offline --out artifacts\evaluation
```

No customers, adoption, savings or production deployment are claimed.
