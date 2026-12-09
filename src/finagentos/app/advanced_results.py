"""Persist and independently re-verify advanced window results.

A derived window result is never authoritative on its own.  This module writes
the canonical economic content and its digest into ``advanced_window_result``
and can recompute the result from the verified snapshot inputs, comparing every
field and the digest.  A stored value that no longer recomputes is reported as
tampered or stale, never silently trusted.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from finagentos.data.records import AdvancedWindowRecord
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.periods import FiscalCalendar
from finagentos.domain.serialization import sha256_hexdigest
from finagentos.domain.windows import ReportWindow, WindowType, parse_window_token
from finagentos.kernel.snapshot import Snapshot
from finagentos.verify.advanced import (
    RecomputedWindow,
    recompute_margin_window,
    recompute_metric_window,
    window_result_digest,
)

__all__ = [
    "WindowMismatch",
    "persist_window_results",
    "recompute_from_record",
    "verify_stored_window",
    "window_records",
]


def _text(value: Decimal | None) -> str:
    """Return a canonical decimal string, or an empty string for unavailable."""
    return "" if value is None else canonical_decimal(value)


def _result_id(metric_identity: str) -> str:
    """Return the stable id of one window identity."""
    return sha256_hexdigest(metric_identity.encode("utf-8"))


def _record(
    result: RecomputedWindow,
    *,
    snapshot_id: str,
    metric: str,
    kind: str,
    actual_label: str,
    comparison_label: str,
    created_at: str,
) -> AdvancedWindowRecord:
    """Convert one recomputed result into its stored record."""
    return AdvancedWindowRecord(
        snapshot_id=snapshot_id,
        result_id=_result_id(result.identity),
        window_type=result.window.kind.value,
        window_token=result.window.token,
        metric_identity=result.identity,
        metric=metric,
        kind=kind,
        status=result.status.value,
        currency=result.currency,
        actual_label=actual_label,
        comparison_label=comparison_label,
        source_digest=result.source_digest,
        result_digest=result.result_digest,
        value_text=_text(result.value),
        comparison_text=_text(result.comparison_value),
        variation_text=_text(result.variation),
        ratio_text=_text(result.ratio),
        created_at=created_at,
    )


def window_records(
    snapshot: Snapshot,
    *,
    snapshot_id: str,
    period: str,
    window_types: tuple[str, ...] = ("ytd", "qtd", "rolling_3", "rolling_6", "rolling_12"),
    metrics: tuple[str, ...] = ("revenue", "gross_profit", "operating_result"),
    margin_kinds: tuple[str, ...] = ("gross_margin", "operating_margin"),
    actual_label: str | None = None,
    comparison_label: str | None = None,
    calendar: FiscalCalendar | None = None,
    created_at: str,
) -> tuple[AdvancedWindowRecord, ...]:
    """Build the persistent records of one anchor period, deterministically."""
    records: list[AdvancedWindowRecord] = []
    for window_type in window_types:
        for metric in metrics:
            result = recompute_metric_window(
                snapshot,
                period=period,
                window_type=window_type,
                metric=metric,
                actual_label=actual_label,
                comparison_label=comparison_label,
                calendar=calendar,
            )
            record = _record(
                result,
                snapshot_id=snapshot_id,
                metric=metric,
                kind="amount",
                actual_label=actual_label or snapshot.actual_label,
                comparison_label=comparison_label or snapshot.comparison_basis,
                created_at=created_at,
            )
            records.append(record)
        for margin_kind in margin_kinds:
            result = recompute_margin_window(
                snapshot,
                period=period,
                window_type=window_type,
                kind=margin_kind,
                actual_label=actual_label,
                comparison_label=comparison_label,
                calendar=calendar,
            )
            record = _record(
                result,
                snapshot_id=snapshot_id,
                metric=margin_kind,
                kind="margin",
                actual_label=actual_label or snapshot.actual_label,
                comparison_label=comparison_label or snapshot.comparison_basis,
                created_at=created_at,
            )
            records.append(record)
    return tuple(records)


def persist_window_results(
    writer: WorkspaceWriter,
    records: tuple[AdvancedWindowRecord, ...],
    *,
    actor: str,
    now: str,
) -> int:
    """Persist derived records; returns the number newly written."""
    return writer.record_window_results(records, actor=actor, now=now)


@dataclass(frozen=True, slots=True)
class WindowMismatch:
    """One field in which a stored result disagrees with recomputation."""

    identity: str
    field: str
    stored: str
    recomputed: str


def recompute_from_record(
    snapshot: Snapshot,
    record: AdvancedWindowRecord,
    *,
    calendar: FiscalCalendar | None = None,
) -> RecomputedWindow:
    """Recompute one stored result from the snapshot inputs.

    Raises:
        ValueError: the stored window token cannot be parsed.
    """
    periods = parse_window_token(record.window_token)
    end = periods[-1].key
    if record.kind == "margin":
        return recompute_margin_window(
            snapshot,
            period=end,
            window_type=record.window_type,
            kind=record.metric,
            actual_label=record.actual_label,
            comparison_label=record.comparison_label,
            calendar=calendar,
        )
    if record.kind == "amount":
        return recompute_metric_window(
            snapshot,
            period=end,
            window_type=record.window_type,
            metric=record.metric,
            actual_label=record.actual_label,
            comparison_label=record.comparison_label,
            calendar=calendar,
        )
    raise ValueError(f"stored result {record.metric_identity!r} has unknown kind {record.kind!r}")


def verify_stored_window(
    snapshot: Snapshot,
    record: AdvancedWindowRecord,
    *,
    calendar: FiscalCalendar | None = None,
) -> tuple[WindowMismatch, ...]:
    """Return every disagreement between a stored result and recomputation.

    An empty tuple means the stored identity, status, values, source digest and
    result digest all reproduce.  The check never reads the stored digest as
    truth: it recomputes one and compares.
    """
    recomputed = recompute_from_record(snapshot, record, calendar=calendar)
    expected_digest = window_result_digest(
        identity=recomputed.identity,
        window=recomputed.window,
        status=recomputed.status.value,
        value=_text(recomputed.value) or None,
        comparison=_text(recomputed.comparison_value) or None,
        variation=_text(recomputed.variation) or None,
        ratio=_text(recomputed.ratio) or None,
        currency=recomputed.currency,
        model_version=recomputed.model_version,
        source_digest=recomputed.source_digest,
    )
    # The digest must also reproduce from the *stored* fields, so a record
    # whose text was edited without (or together with) its digest is caught.
    stored_digest = window_result_digest(
        identity=record.metric_identity,
        window=ReportWindow(
            WindowType(record.window_type),
            tuple(period.key for period in parse_window_token(record.window_token)),
        ),
        status=record.status,
        value=record.value_text or None,
        comparison=record.comparison_text or None,
        variation=record.variation_text or None,
        ratio=record.ratio_text or None,
        currency=record.currency,
        model_version=recomputed.model_version,
        source_digest=record.source_digest,
    )
    checks = (
        ("metric_identity", record.metric_identity, recomputed.identity),
        ("window_type", record.window_type, recomputed.window.kind.value),
        ("window_token", record.window_token, recomputed.window.token),
        ("status", record.status, recomputed.status.value),
        ("currency", record.currency, recomputed.currency),
        ("source_digest", record.source_digest, recomputed.source_digest),
        ("value_text", record.value_text, _text(recomputed.value)),
        ("comparison_text", record.comparison_text, _text(recomputed.comparison_value)),
        ("variation_text", record.variation_text, _text(recomputed.variation)),
        ("ratio_text", record.ratio_text, _text(recomputed.ratio)),
        ("result_digest", record.result_digest, expected_digest),
        ("result_digest_integrity", record.result_digest, stored_digest),
    )
    return tuple(
        WindowMismatch(record.metric_identity, field, stored, expected)
        for field, stored, expected in checks
        if stored != expected
    )
