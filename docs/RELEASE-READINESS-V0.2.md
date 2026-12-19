# FinAgentOS v0.2 — acceptance matrix and release readiness

> **Superseded for the release decision.** This is the v0.2 milestone record.
> Current release-candidate evidence is in `docs/FINAL-RELEASE-AUDIT.md`; the
> v0.2 figures below describe that tree, not RC1.

Status vocabulary: **PASS** (executed evidence), **PARTIAL** (implemented with a
named limitation), **FAIL** (tested and failed), **NOT RUN** (not executed),
**OUT OF SCOPE** (another milestone).

Owner-executed baseline at the start of this session: 812 Python tests passed,
9 frontend tests passed, ruff/format/TypeScript/Vite clean at `ee7374f`.

## 1. Preflight corrections

| Item | Status | Evidence |
|---|---|---|
| Four Mypy `no-any-return` errors | PASS | Runtime JSON narrowing in both API tests; `mypy .` → "no issues found in 212 source files" |
| Runtime workspace ignored by Git | PASS | Root-anchored `/finagentos-workspaces/`; `git check-ignore` resolves; no runtime file appears in `git status` |
| Test-runtime investigation | PASS | End-to-end timing breakdown measured; see §5 |

## 2. v0.2 product-quality baseline

| Check | Status | Evidence |
|---|---|---|
| November revenue 48,100 / 44,000 / +4,100 / 9.32 % | PASS | Independently re-derived from `demo_sources/*.csv` with `Decimal` in `test_public_demo_fixture.py` and `test_api_overview_identity.py` |
| Gross profit 37,535 / 33,000 / +4,535 / 13.74 % | PASS | Same independent recomputation |
| Operating result −22,085 with favourable +915 (3.98 %) | PASS | Card separates loss from favourability; asserted in both suites |
| Gross margin 78.04 % / 75.00 % / +3.04 pp | PASS | Ratio identity and percentage-point labelling asserted |
| Operating margin −45.91 % / −52.27 % / +6.36 pp | PASS | Same |
| CLI/API financial identity | PASS | `tests/integration/api/test_cli_api_consistency.py` (separate process, same workspace) |
| Enforced offline operation | PASS | `tests/integration/api/test_offline_operation.py` |
| Request/multipart limits, workspace isolation, provider boundaries, review closure, export consistency | PASS | Existing B11/B12 suites, re-run in this session |

## 3. AI evaluation framework

| Item | Status | Evidence |
|---|---|---|
| Versioned dataset (24 scenarios, 25 required facts) | PASS | `evaluation/dataset/v1/northwind-2026-11.json`, digest `9715994…` |
| Hand-derived expectations independent of the kernel | PASS | Oracle fixture can only match if dataset value == kernel cell; CSV re-derivation test |
| Transparent scoring (coverage ≠ pass rate) | PASS | `tests/unit/evaluation/test_scoring.py` |
| Offline contract runs | PASS | `eval offline`: oracle 21/21 complete, coverage 1.0; adversary 3/3 refusals honoured |
| Stored results, no secrets/paths | PASS | Canonical JSON per fixture; reproducibility test normalises duration only |
| Live model evaluation | NOT RUN | No owner authorisation; zero provider calls in this session |
| Provider dry-run inspection | PASS | `agent-live --dry-run` (no adapter constructed, no socket; tripwire tests) |

## 4. B13 static demo

| Criterion | Status | Evidence |
|---|---|---|
| AC-11.6 modes separated, reproducible build | PASS | Transport swap; two isolated builds byte-identical (`demo-fixture.json` + 5 reports) |
| AC-11.7 no backend, no inference, no credentials | PASS | Bundle scan: no `/api/v1`, provider host, `Bearer`, `sk-`, `FINAGENTOS_API_KEY`; browser trace shows only same-origin assets |
| AC-20.1 static bundle only | PASS | `demo_site/dist` = HTML/CSS/JS/JSON |
| AC-20.2 no key/account/network beyond own files | PASS | Bundle scan + network trace |
| AC-20.3 numbers precomputed and regenerable | PASS | Generator uses the real kernel/API; byte-identical rebuild test |
| AC-20.4 no live inference, labelled precomputed | PASS | Assistant shows `scripted simulation` and `precomputed scripted trace` |
| AC-20.5 synthetic data only | PASS | Seeded Northwind company; leak scan |
| AC-20.6 published to GitHub Pages over HTTPS | NOT RUN | Publishing is explicitly out of scope for this session; no CI job added |

B13 overall: **PARTIAL** — the static application builds, runs and is validated
locally; CI publishing and deployment remain owner decisions.

## 5. Suite-timing investigation

Measured on this machine in this session (idle except for the named run):

| Group | Tests | Time |
|---|---|---|
| `tests/property` | 51 | 169.4 s |
| `tests/ingest/test_ingest_performance.py` | 1 | 130.2 s (assertion `< 120 s` → **FAIL**) |
| `tests/integration/api` + evaluation + agent-demo + CLI | 166 | 111.0 s |
| Everything else (`unit`, `golden`, `report`, `architecture`, …) | ~490 | remainder of the 258 s non-API run |

Conclusions:

* The new 48 tests are not the cause: the whole api/evaluation/agent-demo/CLI
  block is 111 s, and `test_cli_api_consistency.py` is ~2.4 s per case.
* Two pre-existing tests dominate: the property profile (`max_examples=1000`,
  unchanged since `a5137a5`) and the 100 k-row import benchmark.
* The 100 k import is 130 s here against a documented 120 s ceiling. It is
  **not** a tracemalloc artefact: an uninstrumented import of the same file
  measured ~126 s, so instrumentation overhead is ~3 %. The writer already
  flushes with batched `executemany` and one transaction, so this looks like a
  machine/IO characteristic rather than an algorithmic regression. No
  threshold was changed and no ingest code was modified without evidence.
* No sleeps were introduced; the only `time.sleep` in the suite is a 0.3 s fake
  transport delay used to exercise a timeout path.

Recommendation to the owner: re-run
`pytest tests/ingest/test_ingest_performance.py -q -s` on an otherwise idle
machine. If it still exceeds 120 s, profile `WorkspaceWriter.flush` and the
SQLite journal mode before deciding whether the ceiling or the writer changes.

## 6. B14 scope review

`docs/ARCHITECTURE.md` §17 and `docs/PRD.md` place B14 (forecast, 13-week cash
flow, scenario comparison, Excel budget/variance round-trip, mix analysis) on
the **v0.3** line, with FR-20 `SHOULD → v0.3` and FR-21 `LATER (v0.3)`.
B14 therefore is **OUT OF SCOPE** for this Day 2 session; no speculative
forecasting, scenario or multi-period engine was added. Multi-period *display*
exists only as the two periods the seeded company already produces, with
comparison identity enforced by the kernel.

## 7. Release blockers

1. `test_import_100k_rows_without_oom` fails its 120 s gate on this machine
   (130 s). Needs an owner decision: environment, threshold or writer profile.
2. B13 publication (AC-20.6) and the CI publish job are not implemented; the
   static bundle is prepared and validated locally only.
3. No live model has been evaluated; every model score stays NOT RUN until the
   owner authorises a smoke test.
4. The v0.2 documentation set still describes v0.1 in `docs/RELEASE-READINESS.md`;
   this file covers v0.2 instead of rewriting the historical record.
