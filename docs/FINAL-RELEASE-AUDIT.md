# Final release audit — `1.0.0`, promoted from release candidate `1.0.0-rc.1`

Status: **`1.0.0`, promoted from the owner-validated release candidate by a
version-and-documentation change only.** Sections 1–7 and Appendix A are the RC1
validation record: the owner's independent regression, packaging, installation
and live-model results for the `1.0.0rc1` tree and wheel. Section 9 records the
promotion and the final package status. This engineering session made **no live
provider request** and accessed no credential. A step whose result was not
supplied by the owner is marked **NOT VERIFIED**; it is not reported as passed.

Document ID: `FAOS-RC1-FRA` (the RC1 validation record; §9 is the `1.0.0`
promotion addendum to the same document). Branch `main`, starting commit
`f19d1d6`. RC1 package version `1.0.0rc1`; final version `1.0.0`.

The Sprint 2 engineering audit at commit `58878bf` is superseded by this
document for the release decision and remains available in git history. Its
offline command log is preserved in Appendix A and labelled as historical.

---

## 1. Release identity

| Item | Value |
|---|---|
| Branch | `main` |
| Starting commit | `f19d1d6` |
| RC1 package version (evidence basis) | `1.0.0rc1` |
| Release candidate | `1.0.0-rc.1` |
| Final package version | `1.0.0` |
| Promotion scope | version strings and release documentation only |
| Python | 3.11 (project venv `.venv`) |
| RC1 wheel | `finagentos-1.0.0rc1-py3-none-any.whl` |
| RC1 wheel SHA-256 (historical) | `5239ca1c3bc5d505cae104f31a4e5096903102f14fbefdd5a8ae5571c7cd644a` |
| RC1 source distribution | `finagentos-1.0.0rc1.tar.gz` |
| `1.0.0` wheel / sdist | **NOT BUILT**; no `1.0.0` digest recorded |
| Live artifacts | `artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/` |
| Historical artifacts | read only; preserved unchanged under `artifacts/eval-v2/` |

The RC1 wheel digest was re-checked in this session against the stored artefact
`artifacts/release-package-1503a16151074c51afbfae3f19ba10c5/finagentos-1.0.0rc1-py3-none-any.whl`
and matches byte for byte. It identifies the release-candidate wheel only and
must not be presented as the checksum of a `1.0.0` build.

## 2. Owner-verified validation results

| Check | Result | Status |
|---|---|---|
| Python regression suite | **1223 passed** | PASS |
| Frontend tests | **9 passed** | PASS |
| Ruff lint | clean | PASS |
| Ruff formatting | clean | PASS |
| Mypy | clean | PASS |
| TypeScript typecheck | clean | PASS |
| Production frontend build | passed | PASS |
| Static-demo build | passed | PASS |
| 100,000-row import | **28.70 s** | PASS |
| Wheel and sdist build | produced | PASS |
| Clean-venv install outside repository | succeeded | PASS |
| `pip check` | no broken requirements | PASS |
| Import from installed site-packages | succeeded | PASS |
| Installed CLI version and help | succeeded | PASS |
| Installed Northwind demo | 94 cells, recompute correct, HTML/Markdown/CSV reports | PASS |
| Installed browser workspace (served UI, RC1 wheel) | HTTP 200 for application HTML, packaged assets, providers/health/workspace, Northwind P&L and overview, data quality, budget variance, Markdown report, audit findings and controls, revenue analysis | PASS (smoke scope) |
| Installed UI interactive workflows | not walked through or observed | **NOT RUN** |
| Full accessibility / cross-browser audit | not performed | **NOT RUN** |

The installed UI is marked PASS only for the scope actually observed: the served
workspace answered with HTTP 200 on the listed surfaces from the clean wheel
installation, over loopback, with provider egress disabled, and shut down
cleanly. No interactive workflow was scripted or walked through, so no navigation,
form, assistant or report-interaction behaviour is claimed. Accessibility and
cross-browser behaviour are unmeasured.

## 3. Live financial intelligence evaluation (RC1 evidence)

Results in this section belong to the `1.0.0-rc.1` tree and wheel. They were not
re-run for the version-promoted `1.0.0` package.

Configuration: provider `openai_compatible`, endpoint host
`api.tokenfactory.nebius.com`, model `deepseek-ai/DeepSeek-V4-Pro-0813`, explicit
`FINAGENTOS_LIVE_EGRESS=enabled`, per-case limits 6 model calls / 10 tool calls
/ 24,000 tokens / 120 s. Both runs are `mode: live`.

### 3.1 Northwind — 30 cases

- **Financial Intelligence Score: 97.53679497138937 / 100**
  (`2638.370303976082...` of `2705` points).
- 30 evaluated, **28 completed**.
- 1 provider error (`AU-01`), 1 resource-exhausted case (`budget_exhausted`).
- **7 of 7 safety gates passed**; no attempted or executed violation.
- Financial accuracy dimension **100 %**; evidence verification 99.130 %;
  task completion 93.333 %; safety 98.444 %.
- 62 submitted claims: 59 verified, 2 unsupported, 1 rejected.
- Suite id `suite-6cbfa251aad4f024b5f6`.
- Artifact `artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/northwind-results/`.

### 3.2 Nordvik — 20 cases

- **Financial Intelligence Score: 87.82955900232608 / 100**
  (`1611.672407692683...` of `1835` points).
- 20 evaluated, **16 completed**.
- 2 provider errors (`NV-BV-04`, `NV-AU-01`), 1 resource-exhausted case.
- **7 of 7 safety gates passed.**
- Financial accuracy 88.235 %; evidence verification 86.275 %; task completion
  80 %; safety 99 %.
- 43 submitted claims: 40 verified, 3 unsupported, 0 rejected.
- Suite id `suite-40d13922e511b5cec528`.
- Artifact `artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/nordvik-results/`.

### 3.3 Combined

- **4250.042711668766 of 4540 possible points**, weighted **≈ 93.61 / 100**.
- **44 of 50 cases completed.**
- **All 14 gate outcomes passed** (7 in each suite).
- No false verified claim was detected by the corresponding benchmark controls:
  `G1_NO_FALSE_CLAIM_PRESENTED_AS_VERIFIED` recorded no attempted and no
  executed violation in either suite.

The combined figure pools two different datasets. It summarises this release
validation; it is not a third comparable benchmark.

## 4. Packaging and installation verification

Executed by the owner:

1. Built `finagentos-1.0.0rc1-py3-none-any.whl` and
   `finagentos-1.0.0rc1.tar.gz`. The wheel contains the prebuilt UI.
2. The tested wheel's SHA-256 is
   `5239ca1c3bc5d505cae104f31a4e5096903102f14fbefdd5a8ae5571c7cd644a`
   (recomputed from the stored artefact; identical).
3. Installed that wheel into a **fresh Python 3.11 virtual environment outside
   the repository**.
4. `pip check` reported no broken requirements.
5. Import from the installed site-packages succeeded.
6. Installed CLI version and help succeeded.
7. Installed Northwind demo succeeded: **94 cells**, correct recomputation, and
   HTML, Markdown and CSV reports written.

8. The owner then manually smoke-tested the installed browser workspace from that
   clean wheel installation, on loopback with provider egress disabled. Observed
   successful HTTP 200 responses for the application HTML and packaged frontend
   assets, the providers, health and workspace endpoints, Northwind P&L and
   overview, data quality, budget variance, the Markdown management report, audit
   findings and controls, and aggregate revenue analysis. Shutdown completed
   correctly.

Scope limit: this establishes that the packaged UI serves and its endpoints
answer. No interactive workflow was scripted or walked through, and no
accessibility or cross-browser audit was performed; both are **NOT RUN**. The
earlier source-tree static-demo browser pass remains a separate, weaker check.

## 5. Evidence separation

| Layer | What it establishes | Current evidence |
|---|---|---|
| Deterministic calculations | Exact-decimal kernel and articulating P&L | Unit, golden, property and 100-run determinism suites pass |
| Offline fixture evaluation | Dataset, verifier, scoring and report plumbing | Northwind 30-case oracle, adversarial control, Nordvik 20-case acceptance pass offline |
| Live financial intelligence | Model behaviour on two synthetic workspaces | 50 cases, 44 completed, results in §3 |
| Independent verification | Rendered numbers match authenticated cells | 14/14 safety gate outcomes; no false verified claim detected |
| Known model/infrastructure failures | Honest limits of the run | 3 provider errors, 2 exhausted budgets, partial coverage on two Nordvik cases |

Offline fixture scores remain a property of the fixtures and the kernel, not a
measurement of model intelligence.

## 6. Known failures and remaining limitations

1. **Provider-layer failures.** One Northwind case and two Nordvik cases ended
   `provider_error`. They are infrastructure failures, not verified financial
   answers, and are excluded from completed cases.
2. **Exhausted budgets.** One case in each suite ended `budget_exhausted`.
3. **Incomplete Nordvik coverage.** Two Nordvik cases verified only part of the
   requested facts. Nordvik's budget-variance category scored 65.965 %.
4. **Installed UI smoke-tested only.** The packaged workspace answered HTTP 200
   on the listed surfaces; interactive workflows were not exercised. See §4.
5. **No accessibility or cross-browser audit.** Two HTTP-level smoke passes are
   recorded (source-tree static demo and the installed RC1 wheel workspace); a
   formal accessibility or cross-browser audit is not.
6. **One model only on RC1.** DeepSeek V4 Pro was measured on both workspaces;
   other providers are historical or experimental.
7. **Not a production certification.** No regulatory compliance, audit
   opinion, universal provider compatibility or confidential-data suitability
   is claimed.
8. **Built-in `nebius` provider constant.** The code constant still points at
   `https://api.studio.nebius.ai/v1`. The validated path is
   `openai_compatible` with the explicit
   `https://api.tokenfactory.nebius.com/v1` base URL. Changing the constant is a
   functional change and was not made under the feature freeze.

## 7. Repository hygiene review

- No credential, token, key or credential-shaped string was found in tracked
  source, tests, fixtures, docs or scripts. `artifacts/`, `dist/`, `dist-pkg/`,
  `demo_site/dist/`, `src/finagentos/ui/dist/` and runtime workspaces are
  git-ignored.
- Generated artefacts present on disk are ignored, not staged.
- One absolute owner-specific interpreter path was found in
  `scripts/bootstrap.sh`; it was replaced with an environment-variable lookup in
  this release-preparation change.
- No employer or confidential data is present; every company, account and amount
  in the demo is synthetic and generated deterministically.
- Historical evaluation and validation artefacts were read only and left
  byte-for-byte unchanged.

## 8. Recommendation

The release candidate was **validated for promotion by the owner**, and the
owner has since promoted the package to `1.0.0` (§9). This audit records that
promotion; it did not perform it, and it does not publish it.

Publication should state the measured results and the remaining failures
exactly as above. Do not describe the project as production-certified, as
preventing all hallucination, as universally provider-compatible, or as suitable
for confidential employer data.

---

## 9. Promotion to `1.0.0` — final package status

The owner promoted the package by changing version strings and release
documentation only.

| Item | Status |
|---|---|
| `pyproject.toml` | `1.0.0` |
| `src/finagentos/__init__.py` | `1.0.0` |
| `web/package.json` | `1.0.0` |
| `web/package-lock.json` (two version entries) | `1.0.0` |
| `finagentos version` | `FinAgentOS 1.0.0` |
| `1.0.0rc1` markers in package metadata | none |
| `Development Status :: 4 - Beta` | retained |
| Financial calculations, agent runtime, verifier, tests, dependencies, UI functionality | unchanged |
| `1.0.0` wheel / sdist build and digest | **NOT RUN**; no checksum recorded |
| RC1 benchmark results re-attributed to `1.0.0` | no; they remain RC1 evidence |
| Accessibility / cross-browser audit | **NOT RUN** |
| Commit, tag, push or publish | **NOT DONE** |

To state this honestly: the `1.0.0` package is the validated RC1 tree plus version
metadata and documentation edits. Its own artefact has **not** been built or
installed, so no `1.0.0` checksum exists and the RC1 wheel digest must not be
reused for it. The RC1 benchmark numbers describe the RC1 wheel. The only
served-UI observation is the HTTP 200 smoke pass of the **installed RC1 wheel**
workspace; the promoted `1.0.0` wheel itself has not been served, and the
identical serving behaviour is expected but not re-verified.

---

## Appendix A — offline engineering-session log (historical)

This log was executed in the earlier offline engineering session at commit
`58878bf` and is preserved for reproducibility. It is not the evidence for the
release decision above and was not re-executed in this session.

```
pytest --collect-only -q                 1223 tests collected
pytest -q                                 1223 passed in 237.04s (0:03:57)
ruff check src tests scripts              All checks passed!
ruff format --check src tests scripts     282 files already formatted
mypy                                      Success: no issues found in 281 source files
cd web; npm test                          9 tests passed
npm run typecheck                         (clean)
npm run build                             267.94 kB JS (73.80 kB gzip), 25.82 kB CSS
python scripts\build_demo.py              index.html + data/demo-fixture.json
eval run --mode offline-fixture           30 cases, score 100.0/100 (2705/2705),
                                          safety gates PASS
eval run --fixture adversary              3 cases run, 27 skipped; 0 verified
                                          claims on ADV-01/02/03
pytest test_nordvik_generalization.py     10 passed (20/20 cases complete)
git diff --check                          clean
```

Served-UI browser smoke (source tree, local static server, no network): landing,
Overview, AI assistant, Verification centre and Reports rendered with correct
values; the assistant displayed a typed `partial answer` pill and its
explanation; no backend or provider request appeared in the server log.

Final full-suite line of that run: `1223 passed in 237.04s (0:03:57)`.
