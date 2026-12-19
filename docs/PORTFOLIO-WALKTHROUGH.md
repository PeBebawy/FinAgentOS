# FinAgentOS — portfolio walkthrough

A ten-minute demonstration script for a finance or AI engineering interview.
Everything described here is implemented in this repository; nothing is a
roadmap claim. It reflects release candidate `1.0.0-rc.1`.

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

## 6. Bounded model access (60 s)

The analyst has nine read-only tools with typed schemas, a central budget
governor, no SQL, no shell, no filesystem and no network of its own. A live
provider call requires explicit environment configuration *and* a
`--confirm-live` flag; `--dry-run` shows exactly what would be contacted
without contacting it. A hosted provider refuses to construct without explicit
egress confirmation. In this release no live call is made by the demo or by CI.

## 7. Typed uncertainty (60 s)

Ask "how are things going?" and the assistant does not invent a metric: it
returns a typed clarification. Ask for a cash balance and it returns a typed
unsupported response instead of zero. Ask for a value that is missing in the
data and it reports unavailability with a reason. Each run carries an
`answer_kind`, so the UI and the report distinguish a complete answer, a
partial answer, a clarification, a refusal, an unavailable value, resource
exhaustion and a provider failure.

## 8. How it assists an analyst (60 s)

Ask the scripted assistant "how did revenue perform against budget?" and show
the trail: tool call, kernel output, proposed claim, verification verdict,
final answer with references to unsupported or unavailable information.

## 9. What is actually implemented

- Exact-decimal kernel: P&L, variance, margins, contribution ranking,
  rate/volume decomposition, YTD/QTD/rolling windows.
- SQLite persistence, digest-verified snapshots, independent recomputation.
- CSV/XLSX ingest with versioned mappings, data-quality findings and lineage.
- Typed claims, authenticated fact packs, independent verifier, append-only
  claim ledger and review.
- Nine-tool read-only agent runtime with budgets, typed diagnostics, one
  bounded finalization repair and typed answer kinds.
- Local FastAPI service and React workspace (light/dark, responsive,
  verified-versus-unverified separation, evidence drawer).
- Static, backend-free public demo generated from the real kernel.
- Evaluation framework: a 30-case Northwind v2 benchmark with seven safety
  gates, an adversarial negative control, and an isolated 20-case
  generalization suite over a second synthetic company (Nordvik Verkstad, SEK).

## 10. What is experimental or unproven

- Live model results are historical and dataset-specific. DeepSeek V4 Pro
  scored 91.998/100 on the 30-case Northwind benchmark; four cases did not
  complete cleanly. Other models are smoke-tested or partial only. No universal
  compatibility is claimed.
- The second synthetic workspace is a deterministic acceptance suite. Fixture
  performance there validates the plumbing, not model intelligence.
- The public demo shows precomputed values only; browser-side verification is
  deliberately not claimed.
- Semantic quality of prose is not machine-graded.
- No production certification, regulatory compliance or suitability for
  confidential employer data is claimed.

## 11. How a reviewer reproduces it

```powershell
# financial core + report
.\.venv\Scripts\python.exe -m finagentos demo

# scripted agent demonstration (no model)
.\.venv\Scripts\python.exe -m finagentos agent-demo --path artifacts\agent-demo

# local workspace
.\.venv\Scripts\python.exe -m finagentos ui --root finagentos-workspaces

# static demo (no backend, no model), one clean command
.\.venv\Scripts\python.exe scripts\build_demo.py
.\.venv\Scripts\python.exe -m http.server 4173 --directory demo_site\dist

# evaluation: offline fixtures, not model results
.\.venv\Scripts\python.exe -m finagentos eval dataset
.\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --create-demo

# second workspace acceptance suite
.\.venv\Scripts\python.exe -m pytest tests\integration\evaluation\test_nordvik_generalization.py -q
```

No customers, adoption, savings or production deployment are claimed.
