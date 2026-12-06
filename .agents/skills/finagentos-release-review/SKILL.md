---
name: finagentos-release-review
description: Review milestone evidence before owner release.
version: 1.0.0
---

# Release and milestone review

## When to use
Use after a milestone, before owner commits, before an internal release or public launch. Default to review-only; make fixes only if the task explicitly authorizes them.

## Procedure
1. Inspect Git status and diff, AGENTS.md, the milestone's PRD/architecture acceptance criteria and relevant implementation/tests. Check the actual working tree rather than trusting completion summaries. Do not access secrets or publish anything.
2. Verify scope, financial correctness, deterministic outputs, lineage, dependency direction, privacy, error handling and missing regression tests. Prioritize material defects over style. Check prior deferred risks such as import version selection, snapshot recovery, read-only database access and cross-platform results when their gates are reached.
3. Reproduce relevant checks using the project venv. Reconcile test collection and pass/fail/skip counts. Record exact commands and observed output. Do not substitute YAML parsing for executed CI, local runs for other OSes, or synthetic tests for external validation.
4. Review package installation, dependency changes and license compatibility as relevant. Scan staged/untracked project artefacts for unintended secrets, personal paths, real financial data and generated files without reading private credential stores. Report only redacted findings. Ensure README and demo labels accurately distinguish planned, implemented, simulated and live functionality.
5. Classify findings: blocker (financial integrity, security, data loss, broken release gate), important (material gap or reliability risk), minor (nonblocking polish). Provide reproducible file/line evidence, impact and minimal correction. Keep deferred items explicit; do not silently waive a gate.
6. Public-release review additionally requires owner-approved branding and licensing, install instructions, synthetic public artefacts, no embedded live keys or mandatory hosted inference, executed CI and applicable release checks. Report external user validation separately from technical readiness.
7. Recommend PASS / CONDITIONAL / FAIL for the milestone with acceptance criteria PASS / PARTIAL / FAIL / NOT RUN. Only the owner commits or publishes. Do not invoke independent reviewers or paid providers unless authorized; distinguish same-agent self-review from independent review.

## Verification
Return a concise findings-first report, evidence, actual check results, unresolved blockers, proposed next step and Git status. Stop on repeated failures; avoid rewriting large documents or inflating scope.
