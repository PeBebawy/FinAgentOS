"""Deterministic state digest of a kernel snapshot (PRD §7.7, NFR-13).

The digest is the lowercase hexadecimal SHA-256 of the canonical JSON of the
snapshot: sorted keys, canonical decimal strings, fixed separators, UTF-8
with LF endings — no locale, no platform, no dictionary insertion order.
The same inputs produce the same digest on every OS and Python version, and
an input-order permutation of the same dataset — or of the same driver
assumptions — produces the same digest as well.
"""

from __future__ import annotations

from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.serialization import sha256_digest
from finagentos.kernel.snapshot import Snapshot

__all__ = ["state_digest"]


def _snapshot_payload(snapshot: Snapshot) -> dict[str, object]:
    """Return the canonical, order-independent payload of a snapshot."""
    accounts = [
        {
            "code": account.code,
            "type": account.account_type.value,
            "sign_rule": account.effective_sign_rule.value,
            "ordinal": account.ordinal,
            "derived": account.derived,
        }
        for account in snapshot.accounts
    ]
    datasets: dict[str, dict[str, object]] = {}
    for dataset in snapshot.datasets:
        rows = []
        for row in dataset.rows:
            payload: dict[str, object] = {
                "account_id": row.account_id,
                "amount_minor": row.amount_minor,
                "batch_id": row.batch_id,
                "period_id": row.period_id,
                "row_id": row.row_id,
            }
            # Dimensions are evidence, not calculation inputs.  They are
            # included only when available so a dimension-free snapshot keeps
            # the digest it had before dimensions travelled through the
            # kernel; a snapshot that carries dimensions is sensitive to them.
            if row.dimensions:
                payload["dimensions"] = dict(row.dimensions)
            rows.append(payload)
        rows.sort(key=lambda item: (item["account_id"], item["period_id"], item["row_id"]))
        datasets[dataset.label] = {"kind": dataset.kind, "rows": rows}
    drivers = [
        {
            "account_id": driver.account_id,
            "assumption_id": driver.assumption_id,
            "dataset_label": driver.dataset_label,
            "period_id": driver.period_id,
            "quantity": canonical_decimal(driver.quantity),
            "rate": canonical_decimal(driver.rate.amount),
            "unit": driver.unit,
        }
        for driver in snapshot.drivers
    ]
    drivers.sort(
        key=lambda item: (
            item["dataset_label"],
            item["account_id"],
            item["period_id"],
            item["assumption_id"],
        )
    )
    return {
        "accounts": accounts,
        "actual_label": snapshot.actual_label,
        "comparison_basis": snapshot.comparison_basis,
        "currency": snapshot.currency.code,
        "currency_exponent": snapshot.currency.exponent,
        "datasets": datasets,
        "drivers": drivers,
        "model_version": snapshot.model_version,
    }


def state_digest(snapshot: Snapshot) -> str:
    """Return the deterministic digest of a kernel snapshot."""
    return sha256_digest(_snapshot_payload(snapshot))
