# FinAgentOS v0.1 — acceptance matrix and release readiness

> **Superseded for the release decision.** This is the v0.1 milestone record.
> Current release-candidate evidence is in `docs/FINAL-RELEASE-AUDIT.md`; the
> v0.1 figures below describe that tree, not RC1.

This is a review document, not a release note. It records what was executed in
the completion session and what remains. It does not convert earlier
completion summaries into evidence.

## Executed checks

| Check | Command | Observed |
|---|---|---|
| Owner full repository suite | `pytest` | **611 passed in 113.58s** (owner-executed before these stabilization changes; reported to this session) |
| Targeted stabilization suite | `pytest tests/unit tests/golden tests/report tests/integration tests/cli tests/property` | **509 passed in 105.10s** |
| Ruff lint | `ruff check src tests` | **All checks passed** |
| Ruff format | `ruff format --check src tests` | **143 files already formatted** |
| Mypy | `mypy` | **Success: no issues found in 143 source files** |
| Synthetic demo (CLI) | `finagentos demo --workspace artifacts/v0.1-demo` | snapshot `snap-2026-11-f205a5f6b07c`, 94 cells, recompute `match`, 1 verified / 6 unsupported / 3 unverifiable |
| Wheel and sdist | `python -m build --no-isolation` (setuptools 84.2.1 from local cache) | `finagentos-0.1.0-py3-none-any.whl`, `finagentos-0.1.0.tar.gz` |
| Clean-venv install | `pip install --no-index --find-links <local> <wheel>` into fresh Python 3.11 venv | installed `finagentos 0.1.0`; `pip check` clean |
| Installed CLI | `finagentos --version`, `finagentos --help` outside the repository | `finagentos 0.1.0`; help exit 0 |
| Installed demo outside repo | `finagentos demo --workspace <scratch>/demo` | 94 cells, recompute `match`, same claim counts |
| 100-run determinism | `pytest tests/integration/test_determinism_100_runs.py` | 100 genuine recomputations identical; 2 passed |
| Schema v2→v3 migration | `pytest tests/integration/test_schema_migration_v2_v3.py` | legacy digest preserved, reason `NULL` not invented, 2 passed |
| Legacy workspace recompute | copy of `artifacts/v0.1-demo`, opened at schema 3 | existing digest preserved, `recompute: match`, idempotent `compute` |
| 100,000-row ingest benchmark | — | **NOT RUN at v0.1**; later measured by the owner on RC1 at **28.70 s** |
| Cross-platform CI (Windows/Linux/macOS × Python 3.11/3.12) | — | **NOT RUN** (no remote repository) |

## B0–B9 matrix

| Milestone | Status | Evidence / limitation |
|---|---|---|
| **B0** repository skeleton, packaging, lint/type/test config | **PASS (local)** | Package import and architecture tests (R1–R5) pass. Wheel and sdist built; clean-venv install verified on Windows. |
| **B1** domain: exact money, periods, accounts, signs, canonical digest | **PASS** | Unit/property tests pass in the focused run. |
| **B2** data: SQLite schema, repositories, append-only log, snapshot store | **PASS** | Integration tests pass; snapshot rollback/orphan-cleanup and v1→v2, v2→v3 migration tests pass. |
| **B3** kernel: P&L articulation, variance, favourability, zero-budget `n/a` | **PASS** | Golden/unit/integration tests pass. |
| **B4** ingest: CSV/XLSX, mapping, validation, data quality | **PASS (functional)** | Import, mapping and validation tests pass. 100k-row performance **NOT RUN**. |
| **B5** kernel v2: rate/volume, residual bound, contribution ranking, drill-through | **PASS** | Golden/property/integration tests pass. |
| **B6** verify v1 + typed claims, field checks, ledger, review closure | **PASS** | 138+ verification/report tests; new text-boundary and pack/ledger binding tests pass. |
| **B7** report: HTML/Markdown/CSV, appendix, banner, injection-safe exports | **PASS** | Cross-format value equality, escaping and data-quality tests pass. Formal accessibility assessment **NOT RUN**. |
| **B8** CLI, exit codes, JSON envelope, synthetic demo | **PASS** | 14 CLI tests plus demo; console script installed and exercised from a clean venv outside the repository. |
| **B9** independent recompute, digests, diff, tamper detection | **PASS** | 11 recompute tests, including source/chart/driver/selection/artefact/cell tampering. |

## Acceptance criteria

| AC group | Status | Notes |
|---|---|---|
| AC-1.1–1.5 local-first, exact money, change log, copyability, no sockets | **PASS (local)** | Domain/storage tests pass. AC-1.4 byte-identical cross-machine copy not run on a second host. |
| AC-2.1–2.7 import, stable ids, SHA evidence, blocking, warnings, quality, mapping version | **PASS (functional)** | Quality counts and blocking tests pass. Source-level blocked counts are not persisted; the storage-derived summary states this. |
| AC-3.1–3.6 articulation, per-line fields, zero budget, golden, cross-OS digest, operating-result sign | **PASS (local)** | AC-3.5 cross-OS **NOT RUN**. |
| AC-4.1–4.5 decomposition identity, no invented drivers, worked example, revenue analogue, residual bound | **PASS** | |
| AC-5.1–5.5 contribution completeness, drill-through, deterministic ties, "other", AI-absent stability | **PASS** | AI-absent is the only mode implemented. |
| AC-6.1–6.6 citation/value checks, reasons, uncited scan, purity, appendix separation, durable ledger | **PASS** | |
| AC-6.7–6.9, 6.10–6.11 typed schema, field-level checks, classification, reviewer closure | **PASS** | Implemented beyond the architecture matrix's v0.1 deferral; see contradiction note. |
| AC-7.1–7.7 optional AI narration, adapter boundary, keys, prompts | **OUT OF SCOPE for v0.1** | No provider is configured; the report emits no AI section and states no live narration is present. |
| AC-8.1–8.6 offline HTML, section set, appendix, banner, Markdown/HTML equality, CSV formula safety | **PASS** | AC-8.2 section order now follows the PRD anchors: data quality before P&L, P&L before variance, variance before cost drivers, appendix last. |
| AC-8.7 one template, separated sections | **PASS** | Facts/annotations/interpretations/hypotheses/recommendations/appendix are separately headed. |
| AC-9.1–9.4 recompute, digest scope, corruption diff, no network | **PASS** | Tampering and recompute classification tests pass. |
| AC-10.1–10.4 CLI help, exit codes, `schema_version`, scriptability | **PASS** | Documented in `docs/CLI.md`; export uses `--export-format` for the artifact while `--format json` remains the envelope. |
| AC-11.1–11.5 demo command, synthetic seed, README path, determinism, W1 coverage | **PASS (local)** | Demo is one command, deterministic across fresh workspaces, and covers import → compute → verify → annotate → report → recompute. |
| AC-12.1–12.8 test suite, property invariants, determinism, honest reporting | **PASS (local)** | A genuine 100-run recomputation test now asserts identical canonical state, results, FactPack digests and storage digests. Full CI matrix still **NOT RUN**. |
| M16–M20 (UI, agent, public static demo) | **OUT OF SCOPE** | Later milestones; not started. |

## Defects found and corrected in this session

1. **Verified facts rendered arbitrary submitted prose.** The HTML facts
   section displayed the raw claim text, so a correct number in misleading
   prose looked verified. Facts now render a deterministic statement from the
   typed claim and kernel cell; submitted text is preserved only in the
   appendix as "Submitted text (not machine-verified)".
2. **Prose currency was ignored.** `EUR 1,200` verified against a claim
   declared in another currency because the text scan dropped the ISO code.
   The scan now refuses a figure attributed to a different currency
   (`currency_mismatch`).
3. **"Percentage points" were treated as a percentage level.** A pp figure
   could match a margin level. It now requires a cited difference cell;
   otherwise `unit_mismatch`.
4. **Malformed snapshot artefacts crashed recompute.** `verify_snapshot_files`
   raised `KeyError` on a cell without `cell_key`. It now raises
   `SnapshotIntegrityError`; recompute classifies the snapshot as
   `invalid_snapshot_artifact`.
5. **An invalid period produced an empty P&L with exit 0.** `pnl_lines` now
   validates the `YYYY-MM` key; the CLI exits `1`.
6. **Ledger claims could be placed beside unrelated values.** A report now
   requires the authenticated fact pack for durable entries and checks each
   entry's snapshot id and fact-pack digest.
7. **Percent CSV values were presentation-rounded.** Machine-readable
   `variance_pct` is now the exact unrounded ratio scaled by 100; HTML and
   Markdown keep two-decimal presentation.
8. **Control characters leaked into HTML.** C0 control bytes are stripped in
   `escape_html`; Markdown replaces them with spaces.
9. **Commit-after-file-write could leave an orphan snapshot directory.** The
   cleanup now surrounds the whole transaction, including commit.

## Specification contradictions and ambiguities

- `docs/ARCHITECTURE.md` §16 defers AC-6.7–6.9 and AC-6.11 (field-level typed
  claims, reviewer closure) to v0.2, while the B6 session scope requires them.
  They are implemented and tested; the matrix above records the divergence
  rather than silently choosing one document.
- AC-8.2 lists a minimal ordered section set; M19 requires four extra
  narrative sections. The implemented report places the AC-8.2 anchors in
  order and adds the required narrative sections before the appendix.
- `--format json` (AC-10.3) and `export --format html|md|csv` (ARCHITECTURE
  §8) collide on one flag name. The export artifact uses `--export-format`;
  the envelope keeps `--format json`.
- PRD §7.4 states residual bounds ≤1 (2 components) and ≤1.5 (3); the earlier
  implementation accepted the loose `n/2` ceiling (`1.5` for three). The
  residual is an integer count of minor units and the proven tight bound is
  `floor(n/2)` (`1` for three); enforcing it is strictly tighter than the PRD
  and inside the documented upper bound. Exhaustive fractional-grid and
  Hypothesis tests cover positive, negative, mixed-sign and half-up ties.
  **Resolved in this session (R-2)**; no financial check was relaxed.
- The PRD says the report contains "narrative (AI section absent or present)";
  v0.1 has no AI section at all and states in the footer that no live AI
  narration or external assets are present.

## v0.1 release-stabilization changes

1. **Exact unavailable reasons survive persistence (schema v3).**
   `model_cell.value_reason` records the kernel reason verbatim
   (`zero_budget`, `missing_actual`, `missing_budget`, `undefined_margin`,
   `no_drivers`, ...). Migration 3 adds the nullable column; a pre-v3 row keeps
   `NULL` and reads back as the documented neutral `missing_value`, never an
   invented cause and never zero. The stored `state_digest` covers the reason
   for v3 cells; `digest_matches_stored` also compares the pre-v3 view so an
   existing snapshot still authenticates and recomputes to `match`. The
   input-derived snapshot id is unchanged; the state digest of a newly recorded
   snapshot differs from its pre-v3 predecessor because the reason is now
   covered. That is the compatibility boundary.
2. **Residual bound tightened to the proven integer bound.** See R-2 above;
   no tolerance or integrity check was relaxed.
3. **Read-only connection boundary for the future agent surface.**
   `open_read_only_workspace()` and `WorkspaceReader.open_read_only()` use
   SQLite `mode=ro` plus `PRAGMA query_only = ON`; attempted INSERT, UPDATE,
   DELETE and DDL are refused by the engine, legitimate queries and digest
   verification still work, and `WorkspaceWriter` refuses a read-only handle.
   The reader exposes no arbitrary-SQL method. This is a capability boundary,
   not a security sandbox; B10 still needs its registry, budget and egress
   controls.

## Release blockers before owner sign-off

1. Owner reruns the full test suite and the 100,000-row ingest benchmark
   (targeted suites and checks were rerun in this session).
2. Execute the cross-platform CI matrix (AC-3.5, AC-12.3); only Windows
   Python 3.11 was executed locally.
3. Owner decisions on public name and licence; the wheel metadata still carries
   the placeholder `https://github.com/example/finagentos` project URL, and no
   publication has occurred.
4. Formal accessibility review and print-layout check (AC-19.4 is designed
   for but not professionally assessed).
5. Documented crash-atomicity limitation between SQLite commit and filesystem
   flush; no strict cross-resource guarantee is claimed.
6. API/UI/agent and the public static demo remain later milestones; v0.1 is a
   CLI financial core only. The read-only connection is prepared, but no agent,
   provider adapter or registry exists yet.

## Recommended next milestone

**Owner-executed full-suite, benchmark and cross-platform CI sign-off**, then
**B10 agent registry and bounded loop** only after the owner accepts the v0.1
core. Packaging and a clean-venv install are now verified locally; the
read-only connection boundary is prepared but no agent, provider adapter or
registry exists. Do not begin B10 in this session.
