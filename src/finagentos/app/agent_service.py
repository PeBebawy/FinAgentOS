"""Trusted application service that binds the agent to a verified snapshot.

This module lives in ``app`` (not ``agent``) on purpose.  It is the only
place that opens a workspace, verifies the snapshot digest, builds the
authenticated fact pack and implements the agent's read-only financial
context.  The agent package never imports ``data`` and never receives a
writer, a raw connection, arbitrary SQL or a filesystem handle.

Every tool result is copied from kernel output.  Money is canonicalised as a
decimal string at this boundary; no binary float is produced or accepted.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from finagentos.agent.audit import AgentRun
from finagentos.agent.budget import BudgetLimits
from finagentos.agent.context import FinancialContext
from finagentos.agent.errors import AgentRequestError, ContextTrustError, ToolExecutionError
from finagentos.agent.evidence import (
    claim_cell,
    claim_cells,
    contribution_cell_keys,
    decomposition_cell_keys,
    leaf_cell_keys,
)
from finagentos.agent.types import AgentSession, FinancialScope
from finagentos.app.money_input import parse_money
from finagentos.data.errors import DataError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.snapshots import digest_matches_stored, recorded_data_schema_version
from finagentos.data.workspace import Workspace, open_read_only_workspace, open_workspace
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.money import Money
from finagentos.domain.periods import FiscalCalendar
from finagentos.kernel.aggregate import aggregate_margin, aggregate_metric
from finagentos.kernel.contributions import Contribution, ContributionRanking, contributions
from finagentos.kernel.decomposition import Decomposition, decompose
from finagentos.kernel.errors import KernelError
from finagentos.kernel.period_compare import PeriodComparison, compare_actual
from finagentos.kernel.pnl import LineKind, PnlLine, PnlStatement, pnl_lines
from finagentos.kernel.snapshot import Snapshot, snapshot_from_reader
from finagentos.kernel.variance import VarianceLine, variance_lines
from finagentos.verify.advanced import (
    MONTHLY_MARGIN_KINDS,
    MONTHLY_METRICS,
    UnsupportedWindowError,
    fact_pack_from_snapshot_with_advanced,
    monthly_identity,
    monthly_margin_identity,
    window_summary_payload,
)
from finagentos.verify.claims import ComparisonBasis
from finagentos.verify.fact_pack import FactPack
from finagentos.verify.ledger import ClaimLedger

__all__ = [
    "WorkspaceAgentContext",
    "build_agent_session",
    "open_agent_context",
    "persist_agent_run",
]


@dataclass
class WorkspaceAgentContext(FinancialContext):
    """A read-only agent context over one verified persisted snapshot."""

    _workspace: Workspace = field(repr=False)
    _reader: WorkspaceReader = field(repr=False)
    _snapshot: Snapshot = field(repr=False)
    _fact_pack: FactPack = field(repr=False)
    _header_workspace_id: str
    _snapshot_id: str
    _state_digest: str
    _model_version: str
    _period: str
    _datasets: dict[str, str]
    _cell_count: int
    _available_periods: tuple[str, ...]
    _calendar: FiscalCalendar

    # -- binding -----------------------------------------------------------

    @property
    def workspace_id(self) -> str:
        """Return the bound workspace id."""
        return self._header_workspace_id

    @property
    def snapshot_id(self) -> str:
        """Return the bound snapshot id."""
        return self._snapshot_id

    @property
    def state_digest(self) -> str:
        """Return the digest verified when the context was opened."""
        return self._state_digest

    @property
    def period(self) -> str:
        """Return the default reporting period."""
        return self._period

    @property
    def currency(self) -> str:
        """Return the snapshot currency."""
        return self._snapshot.currency.code

    @property
    def comparison_basis(self) -> str:
        """Return the recorded comparison basis token."""
        return f"actual_vs_{self._snapshot.comparison_basis}"

    @property
    def available_periods(self) -> tuple[str, ...]:
        """Return the periods the snapshot supports."""
        return self._available_periods

    def assert_trusted(self) -> None:
        """Re-verify the stored snapshot before any financial value is exposed."""
        try:
            self._reader.verify_snapshot(self._snapshot_id)
        except DataError as error:
            raise ContextTrustError(
                f"snapshot {self._snapshot_id!r} failed integrity verification: {error}"
            ) from error
        header = self._reader.snapshot(self._snapshot_id)
        if header is None or header.state_digest != self._state_digest:
            raise ContextTrustError("the snapshot digest changed after the context opened")

    def close(self) -> None:
        """Close the read-only workspace connection."""
        with contextlib.suppress(Exception):
            self._reader.close()
        with contextlib.suppress(Exception):
            self._workspace.close()

    def __enter__(self) -> WorkspaceAgentContext:
        """Enter the context."""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """Close the read-only connection."""
        self.close()

    def fact_pack(self) -> FactPack:
        """Return the authenticated fact pack."""
        return self._fact_pack

    def window_summary(self, *, metric: str, window: str) -> dict[str, object]:
        """Return one authenticated multi-period result of the bound period.

        The exact fact cells the result would be claimed against must exist in
        the authenticated pack; otherwise the window is unsupported and no
        value is returned.  The tool never exposes an unverifiable number.
        """
        self.assert_trusted()
        try:
            payload = window_summary_payload(
                self._snapshot,
                period=self._period,
                metric=metric,
                window=window,
                fact_pack=self._fact_pack,
                calendar=self._calendar,
            )
            keys = payload.get("cell_keys")
            if isinstance(keys, dict):
                descriptors = claim_cells(
                    self._fact_pack,
                    {str(role): str(key) for role, key in keys.items()},
                    labels={role: role.replace("_", " ") for role in keys},
                )
                payload["claim_cells"] = descriptors
                payload["coverage"] = {
                    "window_complete": payload.get("complete") is True,
                    "actual": any(d["role"] == "actual" for d in descriptors),
                }
            return payload
        except UnsupportedWindowError as error:
            raise ToolExecutionError(str(error), code="E_TOOL_UNSUPPORTED_WINDOW") from error
        except ValueError as error:
            raise ToolExecutionError(
                f"unsupported reporting window {window!r}: {error}",
                code="E_TOOL_UNSUPPORTED_WINDOW",
            ) from error

    # -- tools -------------------------------------------------------------

    def financial_metric(self, *, metric: str, period: str) -> dict[str, object]:
        """Return one compact, authenticated monthly financial metric.

        Every number is copied from the kernel's aggregate metric path and is
        bound to the exact fact cell the independent verifier will check.  The
        result never exposes a value whose cell is absent from the
        authenticated pack, so an agent cannot present an unverifiable number.
        """
        self._require_period(period)
        if metric in MONTHLY_MARGIN_KINDS:
            return self._margin_metric(metric, period)
        if metric not in MONTHLY_METRICS:
            supported = ", ".join((*MONTHLY_METRICS, *MONTHLY_MARGIN_KINDS))
            raise ToolExecutionError(
                f"unsupported financial metric {metric!r}; supported aggregate metrics "
                f"are {supported}. A leaf account code is not an aggregate metric; "
                "use get_budget_variance for leaf-account variance.",
                code="E_TOOL_UNKNOWN_METRIC",
            )
        actual_label = self._snapshot.actual_label
        comparison_label = self._snapshot.comparison_basis
        result = aggregate_metric(
            self._snapshot,
            metric=metric,
            periods=(period,),
            actual_label=actual_label,
            comparison_label=comparison_label,
        )
        identity = monthly_identity(
            metric,
            period,
            actual_label=actual_label,
            comparison_label=comparison_label,
        )
        cells = self._metric_cells(
            {
                "actual": f"{identity}:actual",
                "budget": f"{identity}:comparison",
                "variance": f"{identity}:variance",
                "variance_pct": f"{identity}:variance_pct",
            },
            identity,
        )
        limitations = _metric_limitations(
            _METRIC_LABELS[metric],
            period,
            actual_available=result.actual is not None,
            comparison_available=result.comparison is not None,
            missing_reason=result.missing_reason,
            comparison_label=comparison_label,
        )
        if result.variance_pct is None and result.zero_budget:
            limitations.append(
                "The comparison amount is zero, so the relative variance is "
                "undefined; it is not zero percent."
            )
        claim_descriptors = list(cells.values())
        return {
            "metric": metric,
            "label": _METRIC_LABELS[metric],
            "kind": "amount",
            "period": period,
            "currency": result.currency,
            "unit": {"kind": "currency", "scale": 0},
            "account": result.account_code,
            "account_name": result.account_name,
            "comparison_basis": "budget_vs_actual"
            if _is_budget_basis(result.comparison_basis)
            else result.comparison_basis,
            "comparison_dataset": comparison_label,
            "metric_identity": identity,
            "status": result.status.value,
            "actual": _money_text(result.actual),
            "budget": _money_text(result.comparison),
            "variance": _money_text(result.variance),
            "variance_pct": _decimal_text(result.variance_pct),
            "variance_pct_presented": _decimal_text(result.variance_pct_presented),
            "favourability": result.favourability,
            "zero_budget": result.zero_budget,
            "missing_reason": result.missing_reason,
            "limitations": list(dict.fromkeys(limitations)),
            "cells": cells,
            "claim_cells": claim_descriptors,
            "coverage": {
                "metric": metric,
                "actual": result.actual is not None,
                "comparison": result.comparison is not None,
                "variance": result.variance is not None,
                "percentage": result.variance_pct is not None,
            },
            "evidence_row_ids": list(result.lineage_row_ids),
            "note": (
                "Values are copied from the kernel aggregate metric. A financial claim is "
                "verified only when it cites one of these exact cells and its metric identity. "
                "Copy metric_identity, account, period, currency, unit, comparison_basis, "
                "direction and evidence.cell_ids from the matching claim_cells entry."
            ),
        }

    def _margin_metric(self, kind: str, period: str) -> dict[str, object]:
        """Return one compact, authenticated monthly margin."""
        actual_label = self._snapshot.actual_label
        comparison_label = self._snapshot.comparison_basis
        result = aggregate_margin(
            self._snapshot,
            kind=kind,
            periods=(period,),
            actual_label=actual_label,
            comparison_label=comparison_label,
        )
        identity = monthly_margin_identity(
            kind,
            period,
            actual_label=actual_label,
            comparison_label=comparison_label,
        )
        cells = self._metric_cells(
            {
                "actual": f"{identity}:actual",
                "budget": f"{identity}:comparison",
                "difference": f"{identity}:difference",
            },
            identity,
        )
        limitations = _metric_limitations(
            _METRIC_LABELS[kind],
            period,
            actual_available=result.actual_ratio is not None,
            comparison_available=result.comparison_ratio is not None,
            missing_reason=result.missing_reason,
            comparison_label=comparison_label,
        )
        return {
            "metric": kind,
            "label": _METRIC_LABELS[kind],
            "kind": "ratio",
            "period": period,
            "currency": result.currency,
            "unit": {"kind": "ratio", "scale": 0},
            "account": None,
            "account_name": _METRIC_LABELS[kind],
            "comparison_basis": "budget_vs_actual"
            if _is_budget_basis(f"{result.actual_label}_vs_{result.comparison_label}")
            else f"{result.actual_label}_vs_{result.comparison_label}",
            "comparison_dataset": comparison_label,
            "metric_identity": identity,
            "status": result.status.value,
            "actual": _decimal_text(result.actual_ratio),
            "budget": _decimal_text(result.comparison_ratio),
            "difference": _decimal_text(result.difference),
            "difference_presented": _decimal_text(result.difference_presented),
            "favourability": result.favourability,
            "missing_reason": result.missing_reason,
            "limitations": list(dict.fromkeys(limitations)),
            "cells": cells,
            "claim_cells": list(cells.values()),
            "coverage": {
                "metric": kind,
                "actual": result.actual_ratio is not None,
                "comparison": result.comparison_ratio is not None,
                "difference": result.difference is not None,
            },
            "evidence_row_ids": list(result.lineage_row_ids),
            "unit_note": (
                "Margin values are ratios: 1.0 means 100 percent. A difference is in "
                "ratio units, so 0.019 means 1.9 percentage points."
            ),
            "note": (
                "Values are copied from the kernel aggregate margin. A financial claim is "
                "verified only when it cites one of these exact cells and its metric identity. "
                "Copy metric_identity, account, period, currency, unit, comparison_basis, "
                "direction and evidence.cell_ids from the matching claim_cells entry."
            ),
        }

    def _metric_cells(self, keys: dict[str, str], identity: str) -> dict[str, dict[str, object]]:
        """Return the authenticated cell descriptors for one metric identity."""
        cells: dict[str, dict[str, object]] = {}
        for role, cell_key in keys.items():
            cell = self._fact_pack.cell(cell_key)
            if cell is None:
                raise ToolExecutionError(
                    f"the authenticated fact pack has no cell {cell_key!r}; "
                    f"metric {identity!r} is not exposed",
                    code="E_TOOL_UNSUPPORTED_METRIC",
                )
            cells[role] = claim_cell(cell, role=role)
        return cells

    def describe(self) -> dict[str, object]:
        """Return bounded snapshot metadata."""
        return {
            "workspace_id": self.workspace_id,
            "snapshot_id": self.snapshot_id,
            "state_digest": self.state_digest,
            "model_version": self._model_version,
            "period": self.period,
            "currency": self.currency,
            "comparison_basis": self.comparison_basis,
            "available_periods": list(self.available_periods),
            "datasets": dict(self._datasets),
            "cell_count": self._cell_count,
        }

    def pnl(self, period: str, *, section: str | None = None) -> dict[str, object]:
        """Return authoritative P&L lines."""
        self._require_period(period)
        statement = self._statement(period)
        lines = [line for line in statement.lines if _section_matches(line, section)]
        if section not in (None, "all") and not lines:
            raise ToolExecutionError(
                f"section {section!r} is not present in period {period}",
                code="E_TOOL_UNKNOWN_SECTION",
            )
        items = [_pnl_item(line) for line in lines]
        descriptors: list[dict[str, object]] = []
        for line, item in zip(lines, items, strict=True):
            line_descriptors = claim_cells(
                self._fact_pack,
                {
                    "actual": f"{line.cell_key}:actual",
                    "budget": f"{line.cell_key}:budget",
                },
                labels={"actual": "actual", "budget": "comparison"},
                account_name=line.account_name,
            )
            item["cells"] = {
                str(descriptor["role"]): descriptor["cell_key"] for descriptor in line_descriptors
            }
            descriptors.extend(line_descriptors)
        return {
            "period": period,
            "currency": statement.currency,
            "comparison_basis": statement.comparison_basis,
            "section": section or "all",
            "items": items,
            "claim_cells": descriptors,
            "total_count": len(items),
            "complete": True,
            "note": "Values are copied from the kernel P&L; unavailable values "
            "are preserved with their reason and are not zero. Claim identity "
            "fields and the evidence cell key for each actual/budget value are "
            "in claim_cells (also listed per item under 'cells').",
        }

    def budget_variance(
        self, period: str, *, account: str | None = None, min_abs: str | None = None
    ) -> dict[str, object]:
        """Return exact actual-vs-budget variance lines."""
        self._require_period(period)
        lines = variance_lines(self._snapshot, period, self._statement(period))
        if account is not None:
            matching = [line for line in lines if line.account_code == account]
            if not matching:
                supported = sorted(
                    line.account_code for line in lines if line.account_code is not None
                )
                raise ToolExecutionError(
                    f"account {account!r} is not a P&L line in period {period}; "
                    f"known account codes: {', '.join(supported[:30])}. If you meant an "
                    "aggregate metric (revenue, cogs, gross_profit, opex, "
                    "operating_result), use get_financial_metric instead.",
                    code="E_TOOL_UNKNOWN_ACCOUNT",
                )
            lines = matching
        threshold: Decimal | None = None
        if min_abs is not None:
            try:
                threshold = abs(Decimal(min_abs))
            except Exception as error:  # Decimal raises several subclasses
                raise ToolExecutionError(
                    "min_abs is not a canonical decimal string",
                    code="E_TOOL_INVALID_ARGUMENTS",
                ) from error
            if not threshold.is_finite():
                raise ToolExecutionError("min_abs must be finite", code="E_TOOL_INVALID_ARGUMENTS")
        if threshold is not None:
            lines = [
                line
                for line in lines
                if line.variance is None or abs(line.variance.amount) >= threshold
            ]
        items = [_variance_item(line) for line in lines]
        descriptors: list[dict[str, object]] = []
        for line, item in zip(lines, items, strict=True):
            all_keys = leaf_cell_keys(line.cell_key)
            item["cells"] = all_keys
            descriptors.extend(
                claim_cells(
                    self._fact_pack,
                    {
                        "variance": all_keys["variance"],
                        "percentage": all_keys["percentage"],
                    },
                    labels={
                        "variance": "absolute variance",
                        "percentage": "relative variance",
                    },
                    account_name=line.account_name,
                )
            )
        return {
            "period": period,
            "currency": self.currency,
            "comparison_basis": self.comparison_basis,
            "items": items,
            "claim_cells": descriptors,
            "total_count": len(items),
            "complete": True,
            "favorability_rule": "profit-type: positive variance favourable; "
            "cost-type: positive variance unfavourable; zero neutral",
            "percentage_rule": "percentage is a ratio (1 = 100%); a zero budget "
            "has no percentage and is reported with zero_budget=true",
            "note": "Each claim_cells entry is a complete, independently verifiable "
            "fact: copy its metric_identity, account, period, currency, unit, "
            "comparison_basis, direction and evidence.cell_ids. A 'variance' "
            "descriptor's value is the signed actual-minus-budget amount; the "
            "'percentage' descriptor is a relative ratio, never a percentage-point "
            "difference. Each item's 'cells' map gives the exact evidence key for "
            "actual and budget; use get_financial_metric for aggregate totals.",
        }

    def cost_drivers(
        self,
        period: str,
        *,
        account: str | None = None,
        threshold: str | None = None,
        top_n: int | None = None,
    ) -> dict[str, object]:
        """Return the deterministic contribution ranking."""
        self._require_period(period)
        selected = account or "operating_result"
        materiality: Money | None = None
        if threshold is not None:
            try:
                materiality = parse_money(threshold, self._snapshot.currency)
            except Exception as error:
                raise ToolExecutionError(
                    "threshold is not a valid monetary decimal",
                    code="E_TOOL_INVALID_ARGUMENTS",
                ) from error
        try:
            ranking = contributions(
                self._snapshot,
                period,
                selected,
                top_n=top_n,
                materiality_threshold=materiality,
            )
        except KernelError as error:
            raise ToolExecutionError(
                f"the ranking cannot be computed for {selected!r}: {error}",
                code="E_TOOL_UNSUPPORTED_SCOPE",
            ) from error
        return {
            "period": period,
            "selected_account": selected,
            "selected_account_name": ranking.selected_account_name,
            "currency": ranking.currency,
            "comparison_basis": ranking.comparison_basis,
            "status": ranking.status.value,
            "missing_reason": ranking.missing_reason,
            "materiality_threshold": _money_text(ranking.materiality_threshold),
            "materiality_rate": _decimal_text(ranking.materiality_rate),
            "total_variance": _money_text(ranking.total_variance),
            "rounding_residual": _money_text(ranking.rounding_residual),
            "residual_bound_minor_units": _decimal_text(ranking.residual_bound_minor_units),
            "items": [_contribution_item(row) for row in ranking.rows],
            "claim_cells": self._contribution_claim_cells(ranking),
            "total_count": len(ranking.rows),
            "complete": True,
            "coverage": {"contribution_ranking": ranking.status.value == "ok"},
            "interpretation_warning": "Ranked contributions are account-level "
            "variance decompositions, not proven causal relationships.",
            "note": "Each claim_cells entry is a complete, independently verifiable "
            "signed-impact fact. The 'value' is the signed contribution to the "
            "selected line (a cost account's adverse variance is negative).",
        }

    def _contribution_claim_cells(self, ranking: ContributionRanking) -> list[dict[str, object]]:
        """Return the authenticated signed-impact descriptors of a ranking."""
        descriptors: list[dict[str, object]] = []
        for row in ranking.rows:
            descriptors.extend(
                claim_cells(
                    self._fact_pack,
                    contribution_cell_keys(row.contribution_id),
                    labels={"impact": "signed contribution"},
                    account_name=row.account_name,
                )
            )
        return descriptors

    def decomposition(self, period: str, *, account: str) -> dict[str, object]:
        """Return rate/volume decomposition for one leaf account."""
        self._require_period(period)
        try:
            result = decompose(self._snapshot, period, account)
        except KernelError as error:
            raise ToolExecutionError(
                f"no supported decomposition exists for {account!r}: {error}",
                code="E_TOOL_UNSUPPORTED_SCOPE",
            ) from error
        return {
            "period": period,
            "currency": result.currency,
            "account": result.account_id,
            "account_name": result.account_name,
            "unit": result.unit,
            "comparison_basis": result.comparison_basis,
            "has_drivers": result.has_drivers,
            "missing_reason": result.missing_reason,
            "actual_amount": _money_text(result.actual_amount),
            "budget_amount": _money_text(result.budget_amount),
            "total_variance": _money_text(result.total_variance),
            "actual_quantity": _decimal_text(result.actual_quantity),
            "budget_quantity": _decimal_text(result.budget_quantity),
            "actual_rate": _money_text(result.actual_rate),
            "budget_rate": _money_text(result.budget_rate),
            "rate_variance": _money_text(result.rate_variance),
            "volume_variance": _money_text(result.volume_variance),
            "unexplained": _money_text(result.unexplained),
            "rounding_residual": _money_text(result.rounding_residual),
            "residual_bound_minor_units": _decimal_text(result.residual_bound_minor_units),
            "assumption_ids": list(result.assumption_ids),
            "evidence_row_ids": list(result.lineage_row_ids),
            "items": [{"account": result.account_id}],
            "claim_cells": self._decomposition_claim_cells(result, period),
            "total_count": 1,
            "complete": True,
            "coverage": {
                "rate": result.rate_variance is not None,
                "volume": result.volume_variance is not None,
                "unexplained": result.unexplained is not None,
            },
            "interpretation_warning": "Rate, volume and unexplained amounts are an "
            "arithmetic decomposition; they are not proven causes.",
        }

    def _decomposition_claim_cells(
        self, result: Decomposition, period: str
    ) -> list[dict[str, object]]:
        """Return the authenticated component descriptors of one decomposition."""
        keys: dict[str, str] = {}
        roles: list[str] = []
        if result.rate_variance is not None:
            roles.append("rate")
        if result.volume_variance is not None:
            roles.append("volume")
        roles.append("unexplained")
        keys.update(decomposition_cell_keys(result.cell_key, roles))
        account = result.account_code
        if account is not None:
            keys["variance"] = f"{period}:leaf:{account}:variance"
        labels = {
            "rate": "rate effect",
            "volume": "volume effect",
            "unexplained": "unexplained residual",
            "variance": "total variance",
        }
        return claim_cells(self._fact_pack, keys, labels=labels, account_name=result.account_name)

    def compare_periods(
        self, *, metric: str, period: str, basis: str, prior_period: str
    ) -> dict[str, object]:
        """Return an explicit, identity-checked period comparison."""
        self._require_period(period)
        self._require_period(prior_period)
        if basis not in {"prior_vs_actual", "actual_vs_actual"}:
            raise ToolExecutionError(
                f"basis {basis!r} is not supported for a cross-period comparison; "
                "use prior_vs_actual. For an actual-versus-budget comparison use "
                "get_financial_metric (aggregate metric) or get_budget_variance "
                "(leaf account).",
                code="E_TOOL_UNSUPPORTED_COMPARISON",
            )
        if period == prior_period:
            raise ToolExecutionError(
                "a comparison needs two distinct periods",
                code="E_TOOL_UNSUPPORTED_COMPARISON",
            )
        try:
            comparison = compare_actual(
                self._snapshot, metric=metric, period=period, prior_period=prior_period
            )
        except KernelError as error:
            raise ToolExecutionError(
                f"the comparison is not supported: {error}",
                code="E_TOOL_UNSUPPORTED_COMPARISON",
            ) from error
        return self._comparison_payload(comparison)

    def data_quality(self, period: str) -> dict[str, object]:
        """Return recorded data-quality counts, warnings and limitations."""
        self._require_period(period)
        counts = {"rows_read": 0, "accepted": 0, "warning": 0, "blocked": 0}
        reasons: dict[str, int] = {}
        batch_rows: list[dict[str, object]] = []
        limitations: list[str] = []
        for label, batch_id in sorted(self._datasets.items()):
            record = self._reader.batch(batch_id)
            if record is None:
                limitations.append(
                    f"import batch for dataset {label!r} is not present; its "
                    "data-quality counts are unavailable"
                )
                batch_rows.append(
                    {
                        "dataset": label,
                        "batch_id": batch_id,
                        "status": "unavailable",
                        "rows_read": None,
                        "accepted": None,
                        "warning": None,
                        "blocked": None,
                    }
                )
                continue
            rows = self._reader.import_rows(batch_id)
            accepted = sum(1 for row in rows if row.row_status == "accepted")
            warning = sum(1 for row in rows if row.row_status == "warning")
            blocked = sum(1 for row in rows if row.row_status == "blocked")
            counts["rows_read"] += len(rows)
            counts["accepted"] += accepted
            counts["warning"] += warning
            counts["blocked"] += blocked
            for row in rows:
                for code in _reason_codes(row.reason_codes_json):
                    reasons[code] = reasons.get(code, 0) + 1
            batch_rows.append(
                {
                    "dataset": label,
                    "batch_id": batch_id,
                    "status": record.status,
                    "rows_read": len(rows),
                    "accepted": accepted,
                    "warning": warning,
                    "blocked": blocked,
                }
            )
        unavailable = [
            {
                "cell_key": cell.cell_key,
                "metric_identity": cell.metric_identity,
                "reason": cell.value_reason,
            }
            for cell in self._reader.cells(self._snapshot_id)
            if cell.period_id == period and cell.value_text == "" and cell.value_reason
        ]
        if counts["blocked"]:
            limitations.append(
                f"{counts['blocked']} imported rows are blocked and excluded from "
                "the model snapshot"
            )
        if counts["warning"]:
            limitations.append(f"{counts['warning']} imported rows were accepted with a warning")
        if unavailable:
            limitations.append(
                f"{len(unavailable)} financial values in {period} are unavailable; "
                "they are reported with a reason and are not zero"
            )
        limitations.append(
            "Data-quality findings reflect the stored import rows; the original "
            "source files are not re-read by the agent"
        )
        return {
            "period": period,
            "counts": counts,
            "zero_is_measured": True,
            "reason_counts": dict(sorted(reasons.items())),
            "batches": batch_rows,
            "unavailable_values": unavailable[:50],
            "unavailable_count": len(unavailable),
            "items": [{"kind": "batch", **row} for row in batch_rows],
            "total_count": len(batch_rows),
            "complete": True,
            "limitations": list(dict.fromkeys(limitations)),
        }

    def _comparison_payload(self, comparison: PeriodComparison) -> dict[str, object]:
        """Render a cross-period comparison with authenticated side cells."""
        current_cell = f"{comparison.cell_key_current}:actual"
        prior_cell = f"{comparison.cell_key_prior}:actual"
        labels = {
            "current": f"actual ({comparison.period})",
            "prior": f"actual ({comparison.prior_period})",
        }
        descriptors = claim_cells(
            self._fact_pack,
            {"current": current_cell, "prior": prior_cell},
            labels=labels,
            account_name=comparison.account_code,
        )
        return {
            "metric": comparison.metric,
            "account_id": comparison.account_id,
            "account_code": comparison.account_code,
            "metric_identity": comparison.metric_identity,
            "period": comparison.period,
            "prior_period": comparison.prior_period,
            "currency": comparison.currency,
            "comparison_basis": comparison.comparison_basis,
            "current": _money_text(comparison.current),
            "prior": _money_text(comparison.prior),
            "difference": _money_text(comparison.difference),
            "missing_reason": comparison.missing_reason,
            "cell_key_current": current_cell,
            "cell_key_prior": prior_cell,
            "claim_cells": descriptors,
            "evidence_row_ids": list(comparison.lineage_row_ids),
            "items": [{"metric": comparison.metric}],
            "total_count": 1,
            "complete": True,
            "coverage": {
                "current": comparison.current is not None,
                "prior": comparison.prior is not None,
            },
            "difference_note": "The cross-period difference is a kernel value with "
            "no separate fact cell in this evidence contract; cite the current and "
            "prior actual cells rather than claiming the difference as a fact.",
        }

    def source_evidence(
        self, *, cell_key: str | None = None, contribution_id: str | None = None
    ) -> dict[str, object]:
        """Return bounded lineage and source-row evidence."""
        if cell_key is not None:
            payload = self._cell_evidence(cell_key)
            cell = self._fact_pack.cell(cell_key)
            if cell is not None:
                payload["claim_cell"] = claim_cell(cell, role="fact")
            return payload
        assert contribution_id is not None
        payload = self._contribution_evidence(contribution_id)
        impact_key = f"{contribution_id}:impact"
        cell = self._fact_pack.cell(impact_key)
        if cell is not None:
            payload["claim_cell"] = claim_cell(cell, role="impact")
        return payload

    # -- internals ---------------------------------------------------------

    def _require_period(self, period: str) -> None:
        """Refuse a period the snapshot does not support."""
        if period not in self._available_periods:
            raise ToolExecutionError(
                f"period {period!r} is not present in this snapshot; available "
                f"periods: {', '.join(self._available_periods)}",
                code="E_TOOL_UNKNOWN_PERIOD",
            )

    def _statement(self, period: str) -> PnlStatement:
        """Return the kernel P&L statement for one period."""
        return pnl_lines(self._snapshot, period)

    def _cell_evidence(self, cell_key: str) -> dict[str, object]:
        """Return the lineage of one snapshot cell."""
        record = self._reader.cell(self._snapshot_id, cell_key)
        if record is None:
            # Aggregate monthly cells are recomputed from the authenticated
            # kernel snapshot rather than materialised per period.  Their
            # evidence is still available from the authenticated fact pack.
            cell = self._fact_pack.cell(cell_key)
            if cell is None:
                raise ToolExecutionError(
                    f"cell {cell_key!r} is not part of this snapshot",
                    code="E_TOOL_UNKNOWN_CELL",
                )
            rows = self._rows_for(cell.evidence_row_ids, cell.lineage_batch_ids)
            return {
                "kind": "cell",
                "snapshot_id": self._snapshot_id,
                "cell_key": cell.cell_key,
                "metric_identity": cell.metric_identity,
                "account_id": cell.account_id,
                "period": cell.period,
                "currency": cell.currency,
                "unit": {"kind": cell.unit.kind.value, "scale": cell.unit.scale},
                "comparison_basis": cell.comparison_basis.value,
                "direction": cell.direction.value,
                "value": None if cell.value is None else canonical_decimal(cell.value),
                "value_reason": cell.value_reason,
                "lineage": {
                    "batch_ids": list(cell.lineage_batch_ids),
                    "source_sha256s": list(cell.lineage_source_sha256s),
                    "row_ids": list(cell.evidence_row_ids),
                    "model_version": self._model_version,
                },
                "rows": rows,
                "total_count": len(rows),
                "complete": True,
            }
        lineage = self._reader.cell_lineage(self._snapshot_id, cell_key)
        row_ids = () if lineage is None else lineage.row_ids
        batch_ids = () if lineage is None else lineage.import_batch_ids
        rows = self._rows_for(row_ids, batch_ids)
        return {
            "kind": "cell",
            "snapshot_id": self._snapshot_id,
            "cell_key": record.cell_key,
            "metric_identity": record.metric_identity,
            "account_id": record.account_id,
            "period": record.period_id,
            "currency": record.currency,
            "unit": {"kind": record.unit_kind, "scale": record.unit_scale},
            "comparison_basis": record.comparison_basis,
            "direction": record.direction,
            "value": record.value_text or None,
            "value_reason": record.value_reason,
            "lineage": {
                "batch_ids": [] if lineage is None else list(lineage.import_batch_ids),
                "source_sha256s": [] if lineage is None else list(lineage.source_sha256s),
                "row_ids": list(row_ids),
                "model_version": None if lineage is None else lineage.model_version,
            },
            "rows": rows,
            "total_count": len(rows),
            "complete": True,
        }

    def _contribution_evidence(self, contribution_id: str) -> dict[str, object]:
        """Return drill-through evidence for a ranked contribution."""
        parts = contribution_id.split(":", 3)
        if len(parts) != 4 or parts[1] != "contribution":
            raise ToolExecutionError(
                "contribution_id is not in the documented "
                "'<period>:contribution:<selected>:<key>' form",
                code="E_TOOL_UNKNOWN_CONTRIBUTION",
            )
        period, _, selected, _key = parts
        self._require_period(period)
        ranking = contributions(self._snapshot, period, selected)
        try:
            row = ranking.drill_through(contribution_id)
        except KeyError as error:
            raise ToolExecutionError(
                f"contribution {contribution_id!r} is not in this snapshot's ranking",
                code="E_TOOL_UNKNOWN_CONTRIBUTION",
            ) from error
        row_ids = tuple(item.row_id for item in row.evidence)
        batch_ids = tuple(sorted({item.batch_id for item in row.evidence}))
        return {
            "kind": "contribution",
            "snapshot_id": self._snapshot_id,
            "contribution_id": row.contribution_id,
            "account": row.account_id,
            "account_name": row.account_name,
            "period": row.period_id,
            "currency": row.currency,
            "signed_contribution": canonical_decimal(row.signed_contribution.amount),
            "actual": _money_text(row.actual),
            "budget": _money_text(row.budget),
            "variance": _money_text(row.variance),
            "favourability": row.favourability.value,
            "evidence_status": row.evidence_status,
            "reason": row.reason,
            "rows": self._rows_for(row_ids, batch_ids),
            "total_count": len(row_ids),
            "complete": True,
            "interpretation_warning": "A contribution is an account variance, not a proven cause.",
        }

    def _rows_for(
        self, row_ids: tuple[str, ...], batch_ids: tuple[str, ...]
    ) -> list[dict[str, object]]:
        """Return bounded source-row evidence for the given row ids."""
        wanted = set(row_ids[:50])
        if not wanted:
            return []
        batches = list(batch_ids)
        if not batches:
            return []
        rows: list[dict[str, object]] = []
        for batch_id in batches:
            record = self._reader.batch(batch_id)
            if record is None:
                continue
            for row in self._reader.import_rows(batch_id):
                if row.row_id not in wanted:
                    continue
                rows.append(
                    {
                        "row_id": row.row_id,
                        "batch_id": batch_id,
                        "account_id": row.account_id,
                        "period": row.period_id,
                        "currency": row.currency,
                        "amount": _minor_text(row.amount_minor, self._snapshot.currency.exponent),
                        "source_sha256": record.source_sha256,
                        "row_status": row.row_status,
                        "dimensions": _dimensions(row.dimension_json),
                    }
                )
                if len(rows) >= 50:
                    return rows
        return rows


def open_agent_context(
    root: Path, snapshot_id: str, *, period: str | None = None
) -> WorkspaceAgentContext:
    """Open a read-only, digest-verified agent context.

    Raises:
        ContextTrustError: the snapshot, its artefacts, its digest or its fact
            pack cannot be authenticated.
    """
    try:
        workspace = open_read_only_workspace(root)
    except DataError as error:
        raise ContextTrustError(f"the workspace cannot be opened read-only: {error}") from error
    reader: WorkspaceReader | None = None
    try:
        reader = WorkspaceReader(workspace)
        header = reader.snapshot(snapshot_id)
        if header is None:
            raise ContextTrustError(f"snapshot {snapshot_id!r} does not exist")
        if header.model_version != reader.workspace_config().model_version:
            raise ContextTrustError(
                "the snapshot model version differs from the workspace model version"
            )
        try:
            reader.verify_snapshot(snapshot_id)
        except DataError as error:
            raise ContextTrustError(
                f"snapshot {snapshot_id!r} failed integrity verification: {error}"
            ) from error
        stored_cells = reader.cells(snapshot_id)
        if (
            digest_matches_stored(
                stored_cells,
                header.state_digest,
                recorded_schema_version=recorded_data_schema_version(header.schema_versions_json),
            )
            is None
        ):
            raise ContextTrustError(
                f"snapshot {snapshot_id!r} does not reproduce its recorded digest"
            )
        manifest = json.loads(header.manifest_json)
        recorded_input = manifest.get("input") if isinstance(manifest, dict) else None
        if not isinstance(recorded_input, dict):
            raise ContextTrustError(
                "the snapshot manifest does not record the selected input datasets"
            )
        raw_datasets = recorded_input.get("datasets")
        if not isinstance(raw_datasets, dict) or not raw_datasets:
            raise ContextTrustError("the snapshot manifest records no datasets")
        datasets = {str(key): str(value) for key, value in raw_datasets.items()}
        for label, batch_id in datasets.items():
            if reader.batch(batch_id) is None:
                raise ContextTrustError(
                    f"selected dataset {label!r} refers to a missing import batch"
                )
        snapshot = snapshot_from_reader(reader, dataset_batches=datasets)
        calendar = FiscalCalendar(reader.workspace_config().fiscal_year_start_month)
        periods = _periods_of(snapshot)
        if not periods:
            raise ContextTrustError("the snapshot carries no financial period")
        selected_period = period or str(recorded_input.get("period") or periods[-1])
        if selected_period not in periods:
            raise ContextTrustError(
                f"recorded period {selected_period!r} is not present in the snapshot"
            )
        pack = fact_pack_from_snapshot_with_advanced(
            reader,
            snapshot,
            snapshot_id,
            period=selected_period,
            calendar=calendar,
        )
        if not pack.is_authenticated:
            raise ContextTrustError("the fact pack is not authenticated")
        if pack.state_digest != header.state_digest:
            raise ContextTrustError("the fact pack digest is not the stored digest")
        if not pack.has_bound_evidence:
            raise ContextTrustError(
                "the fact pack carries no per-cell evidence lineage; financial "
                "facts cannot be exposed without evidence"
            )
        return WorkspaceAgentContext(
            _workspace=workspace,
            _reader=reader,
            _snapshot=snapshot,
            _fact_pack=pack,
            _header_workspace_id=header.workspace_id,
            _snapshot_id=snapshot_id,
            _state_digest=header.state_digest,
            _model_version=header.model_version,
            _period=selected_period,
            _datasets=datasets,
            _cell_count=len(stored_cells),
            _available_periods=periods,
            _calendar=calendar,
        )
    except Exception:
        if reader is not None:
            with contextlib.suppress(Exception):
                reader.close()
        with contextlib.suppress(Exception):
            workspace.close()
        raise


def build_agent_session(
    context: FinancialContext,
    *,
    session_id: str,
    provider_name: str,
    model_id: str,
    external_egress_enabled: bool = False,
    prompt_version: str = "1.0.0",
    limits: BudgetLimits | None = None,
) -> AgentSession:
    """Build the immutable session scope from a trusted context."""
    scope = FinancialScope(
        workspace_id=context.workspace_id,
        snapshot_id=context.snapshot_id,
        state_digest=context.state_digest,
        period=context.period,
        comparison_basis=context.comparison_basis,
        currency=context.currency,
        allowed_periods=context.available_periods,
        permitted_tools=(
            "get_financial_metric",
            "get_pnl",
            "get_budget_variance",
            "get_cost_drivers",
            "get_variance_decomposition",
            "compare_periods",
            "get_data_quality",
            "get_source_evidence",
            "get_window_summary",
            "verify_claim",
        ),
    )
    return AgentSession(
        session_id=session_id,
        scope=scope,
        provider_name=provider_name,
        model_id=model_id,
        prompt_version=prompt_version,
        limits=limits or BudgetLimits(),
        external_egress_enabled=external_egress_enabled,
    )


def persist_agent_run(root: Path, run: AgentRun, *, actor: str, now: str) -> Path:
    """Persist a run's audit record and verified claims through the writer.

    This is a separate, trusted application action.  The agent never calls it
    and never holds a writer.  Only a verifier-sealed, authenticated result is
    recorded in the claim ledger.

    Raises:
        AgentRequestError: the run carries claims but no authenticated result.
    """
    run_dir = root / "logs" / "agent-runs"
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / f"{run.audit.run_id}.json"
    encoded = json.dumps(run.audit.to_json(), indent=2, sort_keys=True) + "\n"
    if path.exists():
        # A repeated identical run (offline demo replay) is idempotent.  A
        # different record with the same derived id is never silently
        # overwritten: earlier audit evidence is preserved.
        existing = path.read_text(encoding="utf-8")
        if existing != encoded:
            raise AgentRequestError(
                f"an audit record for run {run.audit.run_id!r} already exists and differs; "
                "refusing to overwrite earlier audit evidence"
            )
    else:
        path.write_text(encoded, encoding="utf-8", newline="\n")
    verification = run.verification
    if verification is None or not run.claims:
        return path
    if not verification.is_authenticated:
        raise AgentRequestError(
            "refusing to persist claims from a verification that was not produced "
            "by the independent verifier against an authenticated fact pack"
        )
    workspace = open_workspace(root)
    try:
        reader = WorkspaceReader(workspace)
        header = reader.snapshot(run.audit.snapshot_id)
        if header is None:
            raise AgentRequestError("the audit snapshot no longer exists")
        manifest = json.loads(header.manifest_json)
        recorded_input = manifest.get("input") if isinstance(manifest, dict) else None
        raw_datasets = recorded_input.get("datasets") if isinstance(recorded_input, dict) else None
        if not isinstance(raw_datasets, dict) or not raw_datasets:
            raise AgentRequestError("the audit snapshot does not record its datasets")
        datasets = {str(key): str(value) for key, value in raw_datasets.items()}
        snapshot = snapshot_from_reader(reader, dataset_batches=datasets)
        calendar = FiscalCalendar(reader.workspace_config().fiscal_year_start_month)
        anchors = sorted(
            {_anchor_period(claim.identity.period) for claim in run.claims}
            or {max(_periods_of(snapshot))}
        )
        pack = fact_pack_from_snapshot_with_advanced(
            reader,
            snapshot,
            run.audit.snapshot_id,
            period=tuple(anchors),
            calendar=calendar,
        )
        ledger = ClaimLedger(workspace)
        # The demonstration (and any retry of a persisted run) is idempotent:
        # a claim id already in the ledger is never overwritten, and reviewer
        # history is never rewritten.
        fresh = tuple(claim for claim in run.claims if reader.claim(claim.claim_id) is None)
        if fresh:
            ledger.record_verified_run(
                fresh,
                pack,
                registry_version=run.metadata.verification_version,
                actor=actor,
                now=now,
            )
    finally:
        workspace.close()
    return path


# -- formatting helpers ----------------------------------------------------


_METRIC_LABELS: dict[str, str] = {
    "revenue": "Total revenue",
    "cogs": "Cost of goods sold",
    "gross_profit": "Gross profit",
    "opex": "Operating expenses",
    "operating_result": "Operating result",
    "gross_margin": "Gross margin",
    "operating_margin": "Operating margin",
}


def _is_budget_basis(token: str) -> bool:
    """Return whether a recorded comparison basis is an actual-vs-budget basis."""
    try:
        return ComparisonBasis.from_wire(token) is ComparisonBasis.BUDGET_VS_ACTUAL
    except ValueError:
        return False


def _metric_limitations(
    label: str,
    period: str,
    *,
    actual_available: bool,
    comparison_available: bool,
    missing_reason: str | None,
    comparison_label: str,
) -> list[str]:
    """Return deterministic availability limitations of one metric result."""
    limitations: list[str] = []
    reason = missing_reason or "missing_value"
    if not actual_available:
        limitations.append(
            f"{label} actual for {period} is unavailable ({reason}); it is not zero."
        )
    if not comparison_available:
        limitations.append(
            f"{label} comparison ({comparison_label}) for {period} is unavailable "
            f"({reason}); it is not zero."
        )
    return limitations


def _anchor_period(token: str) -> str:
    """Return the last period of a monthly or window claim token."""
    return token.split("..")[-1]


def _periods_of(snapshot: Snapshot) -> tuple[str, ...]:
    """Return the sorted periods present in the snapshot."""
    periods: set[str] = set()
    for dataset in snapshot.datasets:
        for row in dataset.rows:
            periods.add(row.period_id)
    return tuple(sorted(periods))


def _section_matches(line: PnlLine, section: str | None) -> bool:
    """Return whether a P&L line belongs to the requested section."""
    if section in (None, "all"):
        return True
    if section == "revenue":
        return line.account_type == "revenue"
    if section == "cogs":
        return line.account_type == "cogs"
    if section == "opex":
        return line.account_type == "opex"
    if section == "gross_profit":
        return line.kind is LineKind.GROSS_PROFIT
    if section == "operating_result":
        return line.kind is LineKind.OPERATING_RESULT
    return False


def _money_text(value: Money | None) -> str | None:
    """Return a canonical decimal string for Money, or ``None``."""
    return None if value is None else canonical_decimal(value.amount)


def _decimal_text(value: Decimal | None) -> str | None:
    """Return a canonical decimal string, or ``None``."""
    return None if value is None else canonical_decimal(value)


def _minor_text(minor: int, exponent: int) -> str:
    """Render an exact integer minor-unit amount as a canonical decimal string."""
    return canonical_decimal(Decimal(minor).scaleb(-exponent))


def _pnl_item(line: PnlLine) -> dict[str, object]:
    """Render one P&L line as a canonical tool record."""
    return {
        "cell_key": line.cell_key,
        "metric_identity": line.metric_identity,
        "account_id": line.account_id,
        "account_code": line.account_code,
        "account_name": line.account_name,
        "account_type": line.account_type,
        "sign_rule": line.sign_rule,
        "kind": line.kind.value,
        "period": line.period_id,
        "currency": line.currency,
        "actual": _money_text(line.actual),
        "budget": _money_text(line.budget),
        "missing_reason": None if line.missing_reason is None else line.missing_reason.value,
        "formula": line.formula,
        "evidence": {
            "batch_ids": list(line.lineage_batch_ids),
            "row_ids": list(line.lineage_row_ids),
            "source_sha256s": list(line.lineage_source_sha256s),
        },
    }


def _variance_item(line: VarianceLine) -> dict[str, object]:
    """Render one variance line as a canonical tool record."""
    return {
        "cell_key": line.cell_key,
        "metric_identity": line.metric_identity,
        "account_code": line.account_code,
        "account_name": line.account_name,
        "account_type": line.account_type,
        "sign_rule": line.sign_rule,
        "kind": line.kind.value,
        "period": line.period_id,
        "currency": line.currency,
        "actual": _money_text(line.actual),
        "budget": _money_text(line.budget),
        "variance": _money_text(line.variance),
        "variance_pct": _decimal_text(line.variance_pct),
        "variance_pct_presented": _decimal_text(line.variance_pct_presented),
        "favourability": None if line.favourability is None else line.favourability.value,
        "missing_reason": line.missing_reason,
        "zero_budget": line.zero_budget,
        "comparison_basis": line.comparison_basis,
        "formula": line.formula,
        "evidence": {
            "batch_ids": list(line.lineage_batch_ids),
            "row_ids": list(line.lineage_row_ids),
            "source_sha256s": list(line.lineage_source_sha256s),
        },
    }


def _contribution_item(row: Contribution) -> dict[str, object]:
    """Render one ranked contribution."""
    return {
        "contribution_id": row.contribution_id,
        "rank": row.rank,
        "is_other": row.is_other,
        "account_id": row.account_id,
        "account_code": row.account_code,
        "account_name": row.account_name,
        "account_type": row.account_type,
        "period": row.period_id,
        "currency": row.currency,
        "impact_sign": row.impact_sign,
        "actual": _money_text(row.actual),
        "budget": _money_text(row.budget),
        "variance": _money_text(row.variance),
        "signed_contribution": canonical_decimal(row.signed_contribution.amount),
        "favourability": row.favourability.value,
        "evidence_status": row.evidence_status,
        "reason": row.reason,
        "evidence_row_ids": [item.row_id for item in row.evidence],
    }


def _reason_codes(text: str) -> list[str]:
    """Decode one row's recorded reason-code array."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(code) for code in parsed if isinstance(code, str)]


def _dimensions(text: str) -> dict[str, str]:
    """Decode a source row's recorded dimensions."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(key): str(value) for key, value in parsed.items()}
