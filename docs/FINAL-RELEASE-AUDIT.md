# Final release audit — Sprint 1

Status: **offline-validated in this working tree; no live provider request was
made in this session.** Every PASS/FAIL below refers to a command that was
executed here; anything not executed is marked **NOT RUN**.

Document ID: FAOS-S1-FRA | Branch `main`, starting commit `3d67cb0`.

---

## 1. Starting repository state

| Item | Observed |
|---|---|
| Branch | `main` |
| HEAD | `3d67cb0` *feat: unify financial evidence contracts and harden verified financial commentary* |
| Working tree | clean (`git status --porcelain` empty), no stash entries |
| Python | 3.11.9 at `.venv\Scripts\python.exe` |
| Test collection | **1126** tests (matches the owner-verified baseline) |
| Prior session artefacts | none uncommitted; `artifacts/` is git-ignored and intact |
| Interrupted gateway work | **no** partial implementation existed — the tree was at the last commit |

The reported GLM failure (`"type": "claim"`) was reproducible from the source
in this tree: `src/finagentos/agent/tools.py:464`. It was not an artefact of a
half-applied patch.

---

## 2. Feature classification

Classification is against `docs/PRD.md`, `docs/ARCHITECTURE.md` and the
implemented milestones (B0–B15), using this working tree.

| Area | Status | Evidence / note |
|---|---|---|
| Local startup (CLI) | COMPLETE | `finagentos --help` lists 21 subcommands; console script present in `pyproject.toml` |
| Data import (actuals, budget) | COMPLETE | `actuals`, `budget`, `validate`, `budget-import`; ingest tests pass |
| Financial calculations (kernel) | COMPLETE | `compute`, `pnl`, `variance`, `data-quality`; exact-decimal property tests pass |
| Advanced FP&A (`advanced`, `forecast`, `drivers`) | COMPLETE | decomposition, mix, scenario, driver forecast commands present and tested |
| Audit controls (`audit`, `review`, recompute) | COMPLETE | audit + review commands, reviewer status set closed (`human-annotated` only) |
| Excel exports | COMPLETE | `export`, `budget-export`; openpyxl round-trip tests pass |
| Verified AI assistant (offline) | COMPLETE | `agent-demo` runs 7 scripted questions with independent verification |
| Verification centre (CLI + UI) | COMPLETE | `verify`, claim ledger, `verify_claim` tool, UI pages |
| FastAPI service | COMPLETE | `src/finagentos/api`; live provider disabled by config |
| React frontend | COMPLETE | `npm test` 9 pass, `tsc --noEmit` clean, production build 266 kB / 73 kB gzip |
| Static public demo | COMPLETE | `public-demo` command + `npm run build:demo` produce `demo_site/dist` |
| Evaluation framework v2 | COMPLETE | 30-case dataset, 7 gates, JSON/CSV/MD reports, resume, dry-run, live authorisation |
| Provider interoperability | **COMPLETE (this sprint)** | root cause fixed and tested; see `docs/PROVIDER-INTEROPERABILITY.md` |
| Provider diagnostics / containment | **COMPLETE (this sprint)** | classified cases, circuit breaker, secret-free diagnostics |
| Cross-provider capability declarations | PARTIAL | catalogue exists with evidence tags; only DeepSeek V4.1 Flash has owner-live evidence |
| Live model benchmark (current versions) | **NOT VERIFIED** | no live request this session; owner runs §6 |
| Wheel / sdist build + clean-venv install | **NOT RUN** | `build` is not installed in this venv and no new dependency was added; owner runs §5.3 |
| Second synthetic workspace | NOT IMPLEMENTED | deferred; one company/period remains a documented limitation |
| Hostile imported-description workspace | NOT IMPLEMENTED | deferred; boundary injection covered by runtime tests and ADV-04 |
| Semantic commentary grading | DEFERRED by design | human rubric only |

---

## 3. Release blockers

**Genuine blockers (must be closed before a public release claim):**

1. **No live benchmark of the current versions.** The last live evidence
   (`artifacts/eval-v2/live-day3-1`, suite `suite-12a20c1209e390f344d9`, six
   cases) predates the schema export, the capability catalogue, the case
   classification and the disclosure changes. It cannot be presented as
   evidence for this tree. Owner action: `docs/PROVIDER-INTEROPERABILITY.md`
   §7.
2. **One synthetic company, one period.** The benchmark can still be satisfied
   by one workspace configuration. Not a correctness blocker, but it limits
   what a score can mean.
3. **Package installation not verified in this session.** The wheel built
   before this sprint omits the fix; the owner must rebuild, reinstall into a
   fresh venv and run the console script and demo from outside the repository.

**Optional improvements (not blockers):**

* second synthetic workspace with different amounts/periods;
* hostile imported-description workspace variant;
* prices for cost estimation (unknown stays unknown until supplied);
* acting on `finish_reason` explicitly (currently covered by the content gate).

---

## 4. Defects found and corrected in this sprint

| # | Defect | Severity | Fix |
|---|---|---|---|
| 1 | Internal argument type `"claim"` exported verbatim into a provider request (GLM rejection) | blocker | provider-facing schema export + four validation points |
| 2 | Internal argument type `"decimal"` in two tools, same defect class, never observed | blocker (latent) | exported as a patterned canonical-decimal string |
| 3 | No validation of an exported schema before transport; a bad schema cost a provider request | high | local `ToolSchemaError` at construction, definition, serialisation |
| 4 | A suite in which **all 30 cases failed at the provider layer** published a 16.45/100 intelligence score with all gates passing | blocker (misreporting) | deterministic case classification; unscored cases excluded; explicit `score_scope` |
| 5 | No suite containment: a permanent auth failure was retried once per case for the whole suite | high | circuit opens after two matching permanent failures; remaining cases recorded with `circuit_open` |
| 6 | Provider failures persisted as a boolean only; no normalised diagnostics on the case artefact | high | `provider_diagnostics` with allowlisted fields only |
| 7 | Every OpenAI-compatible model inherited a hardcoded capability record | medium | evidence-tagged capability profiles, exact-match lookup, honest default |
| 8 | A kernel-reported limitation (`zero_budget` → undefined percentage) never reached the user; the numeric narrative was suppressed, so the disclosure was lost | medium | kernel sentences are copied into the response limitations |
| 9 | The decomposition caveat said "not proven causes", so the required "not a proven cause" disclosure was absent | low | wording corrected at the commentary layer |
| 10 | Skipped cases had no recorded reason, so "not executed" and "budget cap" were indistinguishable | low | `skipped_reasons` map on the suite |
| 11 | `parse_claim` accepted a payload carrying `status: "verified"` (harmless to the verdict, but a footgun for any consumer reading the raw dict) | medium (defence in depth) | `FORBIDDEN_CLAIM_FIELDS` refused by `parse_claim` and `parse_narrative_claim`; one constant shared with the registry |
| 12 | `ProviderRequest.temperature` was accepted and silently ignored; the adapter always sends `0` | low | a non-zero temperature is now refused with a clear message, so a caller cannot believe sampling was configured |

---

## 5. Validation actually executed

Python 3.11.9, `.venv\Scripts\python.exe`, in `C:\FinAgentOS`.

### 5.1 Results

| Check | Command | Result |
|---|---|---|
| Targeted agent suites | `python -m pytest tests/unit/agent tests/integration/agent tests/integration/evaluation -q` | PASS |
| Full suite | `python -m pytest -q` | see §5.2 |
| Ruff check | `python -m ruff check src tests` | PASS — all checks passed |
| Ruff format check | `python -m ruff format --check src tests` | PASS |
| Mypy | `python -m mypy` | PASS — 275 source files, no issues |
| Frontend unit tests | `cd web; npm test` | PASS — 9 pass, 0 fail |
| TypeScript | `cd web; npx tsc --noEmit` | PASS |
| Production frontend build | `cd web; npm run build` | PASS — 50 modules, 266.31 kB / 73.35 kB gzip |
| Static demo build | `cd web; npm run build:demo` | PASS — `demo_site/dist` |
| Offline oracle benchmark | `eval run --mode offline-fixture` | PASS — 30/30, 100.0/100 (2705/2705), 7/7 gates, suite `suite-7710c829d262dbbb1e37` |
| Offline adversarial control | adversary fixture, 3 probe cases | PASS as a control — 14.0/100, gates PASS, 0 false verified claims |
| `git diff --check` | — | see §5.2 |
| Live provider evaluation | — | **NOT RUN** |
| Wheel / clean-venv install | — | **NOT RUN** |

The oracle 100/100 is framework validation, not a model result.

### 5.2 Full suite and diff check

Executed on the final tree (`3d67cb0` + the changes in this sprint):

```
collect: 1185 tests collected in 2.15s
DIFFCHECK_OK
1185 passed in 234.26s (0:03:54)
```

`git diff --check` exited 0 (no whitespace errors, no conflict markers).

Baseline versus current:

| Measure | Baseline (owner-verified) | Current |
|---|---|---|
| Collected tests | 1126 | **1185** |
| Full suite | 1126 passed | **1185 passed** |
| Failed / errored | 0 | **0** |

Collection grew by 59: 58 new test IDs in five new files plus one new
temperature-contract ID. No test was deleted, skipped, weakened or renamed
away; three tests had a token budget or an assertion updated for a documented
contract change (see §5.3).

### 5.3 Tests changed rather than added

| Test | Change | Why |
|---|---|---|
| `test_agent_metric_coverage.py::test_finalization_reserve_...` | `max_tokens` 15_500 → 17_500 | the exported tool schemas are larger, so the conservative byte estimator reserves more per call; the reserve behaviour under test is unchanged |
| `test_agent_false_premise.py::test_repeated_unknown_cell_verifications_are_bounded` | session `max_tokens` 32_000 → 44_000 (helper gained an optional parameter) | same reason; the bounded-verification behaviour is unchanged |
| `test_agent_commentary.py::test_decomposition_commentary_keeps_the_causal_limit` | assertion "not proven causes" → "not a proven cause" | the caveat wording changed deliberately so the documented disclosure phrase is present |
| `test_provider_contract.py`, `test_provider_diagnostics.py`, `test_provider_live_compatibility.py` | synthetic `ToolDefinition` fixtures gained `"additionalProperties": false` | a tool definition must now be valid external JSON Schema; the fixtures were previously looser than the contract |

### 5.4 Owner command block (PowerShell)

```powershell
$ErrorActionPreference = "Stop"
Set-Location C:\FinAgentOS

.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m ruff format --check src tests
git diff --check

# Frontend
Set-Location C:\FinAgentOS\web
npm test
npx tsc --noEmit
npm run build
npm run build:demo
Set-Location C:\FinAgentOS

# Offline benchmarks (fresh directories; historical artefacts untouched)
.\.venv\Scripts\python.exe -m finagentos.cli eval run --mode offline-fixture `
  --path artifacts\eval-v2\workspace --snapshot snap-2026-11-f205a5f6b07c `
  --run-label owner-s1-offline --out artifacts\owner-s1-offline

.\.venv\Scripts\python.exe -m finagentos.cli public-demo --out demo_site\dist

# Package build + clean-venv install (requires the `build` package on the
# owner's machine; it is deliberately not added to this venv)
.\.venv\Scripts\python.exe -m pip install build
.\.venv\Scripts\python.exe -m build
```

---

## 6. Next live benchmark

Exact commands, acceptance criteria and expected directories are in
`docs/PROVIDER-INTEROPERABILITY.md` §7. Order:

1. one-case GLM smoke test (capability probe) — `artifacts/eval-v2/s1-glm-smoke-1`;
2. six-case GLM benchmark — `artifacts/eval-v2/s1-glm-smoke-6`;
3. full 30-case benchmark per compatible candidate — `artifacts/eval-v2/s1-full-<model-slug>`;
4. reproducible comparison under identical dataset, snapshot, limits and label.

A run is informative only when `overall.evaluated_cases` equals the case count
and `provider_errors` is empty. A run with `not_evaluated_cases > 0` measures
provider availability, not financial intelligence.

---

## 7. Recommendation

The provider-interoperability defect, the reporting defect that turned an
outage into an intelligence score, and the disclosure losses are fixed and
covered by tests. The offline framework, the trust chain and the build gates
are green in this tree.

Release readiness is **conditional**: the tree is ready for the owner's
controlled live validation, and the public release statement should wait for

1. one successful live six-case run with `not_evaluated_cases = 0` and all
   seven gates passing, and
2. a wheel built from this tree and installed into a clean environment.

Until then the honest claim is: *deterministic financial core and verified
agent workflow, offline-validated, live model quality not yet measured on the
current versions.*
