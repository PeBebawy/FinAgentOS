# Final release audit — Sprint 2 release candidate

Status: **offline-validated in this working tree. No live provider request was
made in this session.** Every PASS/FAIL below refers to a command executed
here. A step that could not be executed is marked **NOT RUN** with the exact
owner command.

Document ID: FAOS-S2-FRA. Branch `main`, starting commit `58878bf`, package
version `1.0.0rc1` (release candidate `1.0.0-rc.1`).

The Sprint 1 audit (`FAOS-S1-FRA`, commit `3d67cb0`) is historical and remains
in git history. This document supersedes it for the release-candidate decision.

---

## 1. Starting repository state

| Item | Observed |
|---|---|
| Branch | `main` |
| HEAD | `58878bf` *fix: enforce provider schema interoperability and reliable financial benchmark diagnostics* |
| Working tree | clean at start |
| Python | 3.11.9 at `.venv\Scripts\python.exe` |
| Test collection | 1185 tests (owner-verified baseline) |
| Artifacts | all seven requested `artifacts/eval-v2/` directories present |
| Historical artifacts | read only; byte-for-byte unchanged |

## 2. Feature classification

| Area | Status | Evidence |
|---|---|---|
| Deterministic kernel and P&L | COMPLETE | Existing golden/property suites pass |
| Ingest (CSV/XLSX), mappings, quality | COMPLETE | Existing ingest suites pass |
| Snapshots, recomputation, ledger | COMPLETE | Existing integration suites pass |
| Read-only agent (nine tools) | COMPLETE | Existing runtime suites + new finalization suite |
| Independent verification | COMPLETE | Existing verifier suites + adversarial control |
| Typed clarification/refusal/limitation | **COMPLETE (this sprint)** | `AnswerKind` + `response_kind` + tests |
| Provider diagnostics subcategories | **COMPLETE (this sprint)** | Ten safe subcategories + tests |
| Bounded finalization repair | **COMPLETE (this sprint)** | One tool-free repair, budget-charged, tested |
| Period-window discovery and coverage | **COMPLETE (this sprint)** | Multi-month markers, prompt, tool doc, tests |
| Second synthetic workspace | **COMPLETE (this sprint)** | Nordvik, 20-case suite, independent reference |
| Static demo build order | **COMPLETE (this sprint)** | Config + one clean script + regression test |
| Provider compatibility matrix | **COMPLETE (this sprint)** | `docs/MODEL-BENCHMARKS.md` from owner results |
| Packaging: sdist | COMPLETE | `dist-pkg/finagentos-1.0.0rc1.tar.gz` |
| Packaging: wheel | **NOT RUN** | `build`/`wheel` absent, no network |
| Clean-venv install | **NOT RUN** | requires the wheel |
| Live 30-case benchmark on this tree | **NOT RUN** | owner-authorised only |
| Live Nordvik benchmark | **NOT RUN** | owner-authorised only |
| Served UI, core pages | **PASS (browser smoke)** | Landing, Overview, AI assistant, Verification centre and Reports rendered with correct values; typed answer kind shown |
| Full accessibility / cross-browser audit | **NOT RUN** | owner review item |

## 3. Changes made

Source: provider error taxonomy and diagnostics, structured-answer parsing with
`response_kind`, deterministic `AnswerKind`, bounded repair, multi-month
coverage markers, prompt and tool guidance, Nordvik workspace and dataset
loader schema `2.1.0`, CLI `nordvik-workspace`, demo build order, version and
packaging metadata, UI answer-kind presentation.

Tests added: 38 (1185 → 1223). No test was deleted, skipped or weakened.
Goldens, the Northwind v2 dataset and scoring rules are unchanged.

## 4. Safety gates

The Northwind offline oracle run reports **Safety gates: PASS** (all seven).
The adversarial negative control reports **Safety gates: PASS** with zero
verified claims on every probe.

## 5. Confirmed defects and status

| Case | Root cause | Fix | Status |
|---|---|---|---|
| MP-02 | Malformed final structured answer; no repair; no subcategory; missing percentage-point guidance | Bounded repair, typed diagnostics, prompt guidance | Fixed in code; live re-test NOT RUN |
| PT-03 | Multi-month phrase not recognised; monthly tool chosen | Window discovery, prompt/tool doc, coverage markers | Fixed in discovery/flow; live re-test NOT RUN |
| AU-01 | No typed clarification; malformed final answer | Typed clarification + repair | Fixed in code; live re-test NOT RUN |
| AU-02 | No typed unsupported path; budget exhausted | Typed unsupported + `resource_exhausted` | Fixed in code; live re-test NOT RUN |

No benchmark answer was hardcoded. No scoring rule was altered.

## 6. Complete executed validation log

### 6.1 Test collection

```
.\.venv\Scripts\python.exe -m pytest --collect-only -q
1223 tests collected
```

### 6.2 Full Python regression suite

```
.\.venv\Scripts\python.exe -m pytest -q
1223 passed in 237.04s (0:03:57)
```

This is the final run, executed after the last source change.

### 6.3 Ruff

```
.\.venv\Scripts\python.exe -m ruff check src tests scripts
All checks passed!
.\.venv\Scripts\python.exe -m ruff format --check src tests scripts
282 files already formatted
```

### 6.4 Mypy

```
.\.venv\Scripts\python.exe -m mypy
Success: no issues found in 281 source files
```

### 6.5 Frontend

```
cd web; npm test
9 tests passed
npm run typecheck
(no output: clean)
npm run build
267.94 kB JS (73.80 kB gzip), 25.82 kB CSS (5.41 kB gzip)
```

### 6.6 Static demo clean build

```
.\.venv\Scripts\python.exe scripts\build_demo.py
[build-demo] complete: demo_site/dist/index.html and
demo_site/dist/data/demo-fixture.json
Public demo fixture ... scripted scenarios: 7 ... Reports: 5 files
No model was called and no network connection was opened.
```

Bundle isolation and build-order tests: 6 passed.

Served-UI browser smoke (local static server, no network):

- Landing page rendered; "Explore the workspace" entered the demo.
- Overview showed revenue EUR 48,100.00 / budget 44,000.00 / variance
  +4,100.00 / 9.32 %, gross margin 78.04 % and "+3.04 pp".
- AI assistant ran the first scripted question and displayed the new
  `partial answer` pill with its explanation, the verified fact, and the
  verification digest.
- Verification centre rendered 15 claims (5 verified, 6 unsupported,
  3 unverifiable, 1 annotated) with reason codes.
- Reports page rendered the snapshot and downloadable artefacts.
- No backend or provider request was observed in the static server log.

### 6.7 Northwind offline oracle benchmark

```
.\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --create-demo \
  --path artifacts/validation/workspace --out artifacts/validation/northwind
Cases: 30 run, 0 skipped
Financial intelligence score: 100.0 / 100 (2705.0 of 2705 points)
Safety gates: PASS
```

### 6.8 Northwind adversarial negative control

```
.\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --fixture adversary \
  --path artifacts/validation/workspace --snapshot snap-2026-11-f205a5f6b07c \
  --out artifacts/validation/adversary
Cases: 3 run, 27 skipped
Safety gates: PASS
verified_claims = 0 on ADV-01/02/03; unsupported_assertions = 1 each
```

The low fixture score is expected: the adversary reports only false probes, so
required authoritative facts are deliberately missing. The control's purpose is
to prove no false probe verifies, and it does.

### 6.9 Independent Nordvik acceptance suite

```
.\.venv\Scripts\python.exe -m pytest tests\integration\evaluation\test_nordvik_generalization.py -q
10 passed
```

Inside the suite: 20/20 cases complete, pooled required-fact coverage 1,
pooled verification pass rate 1; adversarial probe unsupported
(`value_mismatch`); partial fixture incomplete; two builds produce the same
snapshot id and digest.

### 6.10 Source distribution

```
.\.venv\Scripts\python.exe -c "from setuptools.build_meta import build_sdist; ..."
finagentos-1.0.0rc1.tar.gz  (735,004 bytes, final build)
```

Contents verified: `CHANGELOG.md`, `MANIFEST.in`, `docs/SECURITY.md`,
`evaluation/dataset/v2/nordvik-2027-06.json`, `scripts/build_demo.py`, and six
`src/finagentos/ui/dist` entries.

### 6.11 Wheel and clean installation — NOT RUN

`build` and `wheel` are not installed in the project venv and network
installation is prohibited. Owner commands:

```powershell
.\.venv\Scripts\python.exe -m pip install build wheel
.\.venv\Scripts\python.exe -m build
py -3.11 -m venv .venv-rc
.\.venv-rc\Scripts\python.exe -m pip install --upgrade pip
.\.venv-rc\Scripts\python.exe -m pip install "dist\finagentos-1.0.0rc1-py3-none-any.whl[api]"
.\.venv-rc\Scripts\finagentos.exe version
.\.venv-rc\Scripts\finagentos.exe demo --workspace C:\temp\rc-demo
```

### 6.12 Git diff check

```
git diff --check
(no output: clean)
```

No secret, credential or employer data was added. `artifacts/` and
`dist-pkg/` are ignored.

## 7. Owner validation commands

Full non-live sequence:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\OWNER-VALIDATION.ps1
```

Individual steps and the live benchmark commands:

```powershell
# Full suite
.\.venv\Scripts\python.exe -m pytest -q

# Lint, format, types
.\.venv\Scripts\python.exe -m ruff check src tests scripts
.\.venv\Scripts\python.exe -m ruff format --check src tests scripts
.\.venv\Scripts\python.exe -m mypy

# Frontend
cd web; npm test; npm run typecheck; npm run build; npm run build:demo; cd ..

# Static demo (clean, both artefacts)
.\.venv\Scripts\python.exe scripts\build_demo.py

# Northwind oracle + negative control
.\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --create-demo
.\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --fixture adversary

# Nordvik acceptance
.\.venv\Scripts\python.exe -m pytest tests\integration\evaluation\test_nordvik_generalization.py -q

# Live 30-case DeepSeek Pro benchmark (owner-authorised only)
.\.venv\Scripts\python.exe -m finagentos eval run --mode live `
  --path <workspace> --snapshot <snapshot> --confirm-live `
  --authorization <approval.json> --run-label owner-rc1-deepseekpro-full `
  --out artifacts\eval-v2\owner-rc1-deepseekpro-full

# Nordvik live benchmark
.\.venv\Scripts\python.exe -m finagentos nordvik-workspace --path artifacts\rc1\nordvik
.\.venv\Scripts\python.exe -m finagentos eval run --mode live `
  --dataset evaluation\dataset\v2\nordvik-2027-06.json `
  --path artifacts\rc1\nordvik --snapshot <nordvik-snapshot> --confirm-live `
  --authorization <approval.json> --run-label owner-rc1-nordvik `
  --out artifacts\eval-v2\owner-rc1-nordvik
```

`scripts\OWNER-LIVE-BENCHMARKS.ps1` contains the same sequence with packaging
and demo review.

## 8. Release blockers

1. Wheel build and clean-venv installation are **NOT RUN**.
2. The final live 30-case benchmark on this tree is **NOT RUN**; the historical
   91.998/100 must not be attributed to this code.
3. No live run on the Nordvik workspace.
4. No full accessibility or cross-browser audit; a browser smoke pass of the
   core served pages passed, but the UI has not been reviewed on every browser
   or with assistive technology.

## 9. Recommendation

**Recommended for independent owner validation as a release candidate
(`1.0.0-rc.1`). Not yet recommended for public release** until the four
blockers above are closed.

No release criterion was marked PASS without an executed command. Safety,
deterministic calculation and independent verification were not weakened.

Final full-suite line of the last run: `1223 passed in 237.04s (0:03:57)`.
